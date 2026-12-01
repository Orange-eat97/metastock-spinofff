[CmdletBinding()]
param(
    [ValidateSet('Offline', 'Database', 'E2E', 'Benchmark', 'OptIn', 'All')]
    [string]$Scope = 'All',
    [ValidateSet('S3Replay', 'S3WorkerLoss', 'S3Explorer2', 'S4WorkerLoss',
        'Outage', 'CoordinatorPartial', 'UpgradeReplay', 'ScaleFullStack',
        'YahooLive')]
    [string]$OptInSuite,
    [switch]$InstallDependencies,
    [switch]$IncludeDisposable,
    [switch]$KeepDisposable,
    [string]$ArtifactRoot = 'qa-artifacts/v0.3/unified'
)

$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path -Parent $PSScriptRoot
$venvRoot = Join-Path $repoRoot '.qa-venvs'
$artifactRootPath = Join-Path $repoRoot $ArtifactRoot
$failures = [System.Collections.Generic.List[string]]::new()

function Ensure-Venv {
    param([string]$Name, [string[]]$InstallArgs)
    $python = Join-Path $venvRoot "$Name/Scripts/python.exe"
    if (-not (Test-Path -LiteralPath $python)) {
        if (-not $InstallDependencies) { throw "Missing $Name QA environment. Re-run with -InstallDependencies." }
        New-Item -ItemType Directory -Force $venvRoot | Out-Null
        & py -3.12 -m venv (Join-Path $venvRoot $Name)
        if ($LASTEXITCODE -ne 0) { throw "Could not create Python 3.12 environment $Name." }
    }
    if ($InstallDependencies) {
        & $python -m pip install @InstallArgs
        if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed for $Name." }
        & $python -m pip check
        if ($LASTEXITCODE -ne 0) { throw "pip check failed for $Name." }
        & $python -m pip freeze --all | Set-Content -Encoding utf8 (Join-Path $artifactRootPath "$Name-freeze.txt")
    }
    return $python
}

function Invoke-QAStep {
    param([string]$Name, [string]$Slug, [string]$Python, [string[]]$Arguments,
          [string]$WorkingDirectory, [hashtable]$Environment = @{})
    Write-Host "`n== $Name =="
    $saved = @{}
    foreach ($key in $Environment.Keys) {
        $saved[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $Environment[$key], 'Process')
    }
    Push-Location $WorkingDirectory
    $savedErrorActionPreference = $ErrorActionPreference
    try {
        # Native tools legitimately write warnings to stderr (for example the
        # backtesting.py compatibility spike). Keep those records in the log
        # and use the native exit code as the test result.
        $ErrorActionPreference = 'Continue'
        & $Python @Arguments 2>&1 | Tee-Object -FilePath (Join-Path $artifactRootPath "$Slug.log")
        $exitCode = $LASTEXITCODE
        if ($exitCode -ne 0) { $failures.Add($Name) }
    }
    finally {
        $ErrorActionPreference = $savedErrorActionPreference
        Pop-Location
        foreach ($key in $Environment.Keys) { [Environment]::SetEnvironmentVariable($key, $saved[$key], 'Process') }
    }
}

function Read-LocalEnvironment {
    $path = Join-Path $repoRoot '.env'
    if (-not (Test-Path -LiteralPath $path)) { throw 'Missing .env. Run scripts/start-local.ps1 first.' }
    $values = @{}
    Get-Content -LiteralPath $path | ForEach-Object {
        if ($_ -match '^([^#=]+)=(.*)$') { $values[$matches[1]] = $matches[2] }
    }
    foreach ($required in @('POSTGRES_DB','POSTGRES_PORT','POSTGRES_PASSWORD','MARKET_RUNTIME_PASSWORD',
            'BACKTEST_RUNTIME_PASSWORD','EVALUATION_RUNTIME_PASSWORD','COORDINATOR_RUNTIME_PASSWORD')) {
        if (-not $values.ContainsKey($required)) { throw "Missing $required in .env." }
    }
    return $values
}

function New-QAPassword { return [guid]::NewGuid().ToString('N') }

function Require-ProcessEnvironment {
    param([string[]]$Names)
    $missing = @($Names | Where-Object { -not [Environment]::GetEnvironmentVariable($_, 'Process') })
    if ($missing.Count) {
        throw ('The selected opt-in suite requires externally prepared disposable fixture values: ' + ($missing -join ', '))
    }
}

function Require-AffirmativeProcessEnvironment {
    param([string[]]$Names)
    Require-ProcessEnvironment $Names
    foreach ($name in $Names) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        if ($value.ToLowerInvariant() -notin @('1','true','yes','approved')) {
            throw "$name must explicitly be one of: 1, true, yes, approved."
        }
    }
}

New-Item -ItemType Directory -Force $artifactRootPath | Out-Null
$rootPython = Ensure-Venv 'v03-root' @('-r', (Join-Path $repoRoot 'requirements-qa.lock'))

if ($Scope -in @('Offline', 'All')) {
    $s1Python = Ensure-Venv 'v03-s1' @('-e', "$repoRoot/services/market-data[test,yahoo]")
    $s2Python = Ensure-Venv 'v03-s2' @('-r', (Join-Path $repoRoot 'services/signal/requirements.lock'), '-e', (Join-Path $repoRoot 'services/signal'))
    $s3Python = Ensure-Venv 'v03-s3' @('-r', (Join-Path $repoRoot 'services/backtest/requirements.lock'), '-e', (Join-Path $repoRoot 'services/backtest'))
    $s4Python = Ensure-Venv 'v03-s4' @('-r', (Join-Path $repoRoot 'services/evaluation/requirements-test.lock'), '-e', (Join-Path $repoRoot 'services/evaluation'))
    $coordinatorPython = Ensure-Venv 'v03-coordinator' @('-r', (Join-Path $repoRoot 'coordinator/requirements.lock'), 'pytest==9.0.2', '-e', (Join-Path $repoRoot 'coordinator'))

    Invoke-QAStep 'S1 v0.2 and v0.3 unit/provider' 'offline-s1' $s1Python @('-m','pytest','tests/test_domain.py','tests/test_refresh.py','tests/test_yahoo_mock.py','-ra','-v',"--junitxml=$artifactRootPath/offline-s1.xml") (Join-Path $repoRoot 'services/market-data')
    Invoke-QAStep 'S2 explorer-1/explorer-2 unit and contract' 'offline-s2' $s2Python @('-m','pytest','tests/unit','tests/contract','-ra','-v',"--junitxml=$artifactRootPath/offline-s2.xml") (Join-Path $repoRoot 'services/signal')
    Invoke-QAStep 'S3 backtesting.py compatibility spike' 'offline-s3-compatibility' $s3Python @('-m','backtest.compatibility') (Join-Path $repoRoot 'services/backtest') @{ PYTHONPATH=(Join-Path $repoRoot 'services/backtest/src') }
    Invoke-QAStep 'S3 regression, execution and contract' 'offline-s3' $s3Python @('-m','pytest','tests/unit','tests/contract','-ra','-v',"--junitxml=$artifactRootPath/offline-s3.xml") (Join-Path $repoRoot 'services/backtest')
    Invoke-QAStep 'S4 unit, contract and numerical parity' 'offline-s4' $s4Python @('-m','pytest','tests/unit','tests/contract','-ra','-v',"--junitxml=$artifactRootPath/offline-s4.xml") (Join-Path $repoRoot 'services/evaluation')
    Invoke-QAStep 'Coordinator v0.2 and v0.3 orchestration' 'offline-coordinator' $coordinatorPython @('-m','pytest','tests/test_engine.py','tests/test_refresh_v03.py','-ra','-v',"--junitxml=$artifactRootPath/offline-coordinator.xml") (Join-Path $repoRoot 'coordinator')
    Invoke-QAStep 'Coordinator CLI surface' 'offline-coordinator-cli' $coordinatorPython @('-m','coordinator','--help') (Join-Path $repoRoot 'coordinator')
    Invoke-QAStep 'Cross-service production source boundary' 'offline-boundaries' $rootPython @('-m','pytest','tests/integration/test_source_boundaries.py','-ra','-v',"--junitxml=$artifactRootPath/offline-boundaries.xml") $repoRoot
}

if ($Scope -in @('Database', 'All')) {
    $cfg = Read-LocalEnvironment; $db=$cfg.POSTGRES_DB; $port=$cfg.POSTGRES_PORT
    Invoke-QAStep 'S1 live publication and v0.3 no-op refresh' 'database-s1' $rootPython @('-m','pytest','services/market-data/tests/integration/test_postgres.py','services/market-data/tests/integration/test_v03_live.py','-ra','-v',"--junitxml=$artifactRootPath/database-s1.xml") $repoRoot @{
        MARKET_TEST_DSN="postgresql://market_runtime:$($cfg.MARKET_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        COORDINATOR_TEST_DSN="postgresql://coordinator_runtime:$($cfg.COORDINATOR_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
    }
    $s3Python = Ensure-Venv 'v03-s3' @('-r',(Join-Path $repoRoot 'services/backtest/requirements.lock'),'-e',(Join-Path $repoRoot 'services/backtest'))
    Invoke-QAStep 'S3 PostgreSQL contract and role boundary' 'database-s3' $s3Python @('-m','pytest','services/backtest/tests/integration/test_database.py','services/backtest/tests/integration/test_v03_live_replay.py::test_runtime_no_upstream_mutation_or_schema_creation','-ra','-v',"--junitxml=$artifactRootPath/database-s3.xml") $repoRoot @{
        BACKTEST_DATABASE_URL="postgresql://backtest_runtime:$($cfg.BACKTEST_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        PYTHONPATH=(Join-Path $repoRoot 'services/backtest/src')
    }
    Invoke-QAStep 'Coordinator PostgreSQL metadata boundary' 'database-coordinator' $rootPython @('-m','pytest','coordinator/tests/integration/test_postgres.py','-ra','-v',"--junitxml=$artifactRootPath/database-coordinator.xml") $repoRoot @{
        RESEARCH_TEST_DSN="postgresql://coordinator_runtime:$($cfg.COORDINATOR_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        PYTHONPATH=(Join-Path $repoRoot 'coordinator/src')
    }
    Invoke-QAStep 'Published SQL contracts and role matrix' 'database-contracts' $rootPython @('-m','pytest','tests/integration/test_sql_contracts.py','-ra','-v',"--junitxml=$artifactRootPath/database-contracts.xml") $repoRoot @{
        QA_ADMIN_DSN="postgresql://postgres:$($cfg.POSTGRES_PASSWORD)@127.0.0.1:$port/$db"
    }
}

if ($Scope -in @('E2E', 'All')) {
    $cfg=Read-LocalEnvironment; $db=$cfg.POSTGRES_DB; $port=$cfg.POSTGRES_PORT
    Invoke-QAStep 'Golden pipeline and Coordinator workflows' 'e2e' $rootPython @('-m','pytest',
        'tests/e2e/test_coordinator_workflow.py','tests/e2e/test_golden_pipeline.py',
        'tests/e2e/test_v03_expanded_fixture.py','tests/e2e/test_v03_refresh_batch.py',
        '-ra','-v',"--junitxml=$artifactRootPath/e2e.xml") $repoRoot @{
        E2E_READER_DSN="postgresql://evaluation_runtime:$($cfg.EVALUATION_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        RESEARCH_TEST_DSN="postgresql://coordinator_runtime:$($cfg.COORDINATOR_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        PYTHONPATH=(Join-Path $repoRoot 'coordinator/src')
    }
}

if ($Scope -eq 'OptIn') {
    if (-not $OptInSuite) { throw '-Scope OptIn requires -OptInSuite.' }
    $cfg=Read-LocalEnvironment; $db=$cfg.POSTGRES_DB; $port=$cfg.POSTGRES_PORT
    $rootPython=Ensure-Venv 'v03-root' @('-r',(Join-Path $repoRoot 'requirements-qa.lock'))
    $s3Python=Ensure-Venv 'v03-s3' @('-r',(Join-Path $repoRoot 'services/backtest/requirements.lock'),'-e',(Join-Path $repoRoot 'services/backtest'))
    $common=@{
        E2E_READER_DSN="postgresql://evaluation_runtime:$($cfg.EVALUATION_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        RESEARCH_TEST_DSN="postgresql://coordinator_runtime:$($cfg.COORDINATOR_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        BACKTEST_DATABASE_URL="postgresql://backtest_runtime:$($cfg.BACKTEST_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        EVALUATION_DATABASE_URL="postgresql://evaluation_runtime:$($cfg.EVALUATION_RUNTIME_PASSWORD)@127.0.0.1:$port/$db"
        QA_ADMIN_DSN="postgresql://postgres:$($cfg.POSTGRES_PASSWORD)@127.0.0.1:$port/$db"
        PYTHONPATH=(Join-Path $repoRoot 'coordinator/src')
    }
    switch ($OptInSuite) {
        'S3Replay' {
            Require-ProcessEnvironment @('BACKTEST_V03_GOLDEN_RUN_ID','BACKTEST_V03_CORRECTED_REVISION','BACKTEST_V03_UPSTREAM_STOPPED')
            Invoke-QAStep 'S3 pinned old-revision replay with S1/S2 offline' 'optin-s3-replay' $s3Python @('-m','pytest','services/backtest/tests/integration/test_v03_live_replay.py::test_actual_golden_old_revision_replays_after_correction_with_upstream_offline','-ra','-v',"--junitxml=$artifactRootPath/optin-s3-replay.xml") $repoRoot $common
        }
        'S3WorkerLoss' {
            Require-ProcessEnvironment @('BACKTEST_V03_ABANDONED_RUN_ID','BACKTEST_V03_ABANDONED_KEY','BACKTEST_V03_ABANDONED_PAYLOAD')
            Invoke-QAStep 'S3 killed-worker recovery and retry' 'optin-s3-worker-loss' $s3Python @('-m','pytest','services/backtest/tests/integration/test_v03_live_replay.py::test_abandoned_job_hidden_same_key_failed_new_key_retry','-ra','-v',"--junitxml=$artifactRootPath/optin-s3-worker-loss.xml") $repoRoot $common
        }
        'S3Explorer2' {
            Require-ProcessEnvironment @('BACKTEST_V03_EXPLORER2_FIXTURE')
            Invoke-QAStep 'S3 actual Explorer 2 mixed universe' 'optin-s3-explorer2' $s3Python @('-m','pytest','services/backtest/tests/integration/test_v03_live_replay.py::test_explorer2_actual_published_mixed_universe','-ra','-v',"--junitxml=$artifactRootPath/optin-s3-explorer2.xml") $repoRoot $common
        }
        'S4WorkerLoss' {
            Require-ProcessEnvironment @('EVALUATION_V03_ABANDONED_RUN_ID','EVALUATION_V03_ABANDONED_KEY','EVALUATION_V03_ABANDONED_PAYLOAD')
            Invoke-QAStep 'S4 killed-process recovery and retry' 'optin-s4-worker-loss' $rootPython @('-m','pytest','tests/e2e/test_v03_evaluation_worker_loss.py','-ra','-v',"--junitxml=$artifactRootPath/optin-s4-worker-loss.xml") $repoRoot $common
        }
        'Outage' {
            Require-ProcessEnvironment @('OUTAGE_BACKTEST_RUN_ID','OUTAGE_SIGNAL_RUN_ID')
            Invoke-QAStep 'S4 with S1/S2/S3 HTTP offline' 'optin-upstream-outage' $rootPython @('-m','pytest','tests/e2e/test_v03_outage_independence.py','-ra','-v',"--junitxml=$artifactRootPath/optin-upstream-outage.xml") $repoRoot $common
        }
        'CoordinatorPartial' {
            Require-ProcessEnvironment @('PARTIAL_VALID_STRATEGY_VERSION_ID','PARTIAL_MARKET_REVISION','PARTIAL_INSTRUMENT_ID')
            Invoke-QAStep 'Coordinator live partial-branch isolation' 'optin-coordinator-partial' $rootPython @('-m','pytest','tests/e2e/test_v03_coordinator_partial.py','-ra','-v',"--junitxml=$artifactRootPath/optin-coordinator-partial.xml") $repoRoot $common
        }
        'UpgradeReplay' {
            Require-ProcessEnvironment @('V03_UPGRADE_REPLAY')
            Invoke-QAStep 'Persisted v0.2 Explorer 1 replay after v0.3 upgrade' 'optin-upgrade-replay' $rootPython @('-m','pytest','tests/e2e/test_v03_upgrade_replay.py','-ra','-v',"--junitxml=$artifactRootPath/optin-upgrade-replay.xml") $repoRoot $common
        }
        'ScaleFullStack' {
            Require-ProcessEnvironment @('V03_SCALE_DISPOSABLE')
            Invoke-QAStep 'Coordinator full-stack 100/500/1000 x 1/3-year matrix' 'optin-scale-full-stack' $rootPython @('scripts/qa/benchmark-full-stack.py','run','--repeats','3') $repoRoot $common
        }
        'YahooLive' {
            Require-AffirmativeProcessEnvironment @('V03_YAHOO_DATA_APPROVED','V03_YAHOO_DISPOSABLE')
            Invoke-QAStep 'Yahoo 3-symbol smoke and 12-symbol live screening' 'optin-yahoo-live' $rootPython @('scripts/qa/run-yahoo-acceptance.py') $repoRoot $common
        }
    }
}

if ($Scope -in @('Benchmark', 'All')) {
    $s2Python=Ensure-Venv 'v03-s2' @('-r',(Join-Path $repoRoot 'services/signal/requirements.lock'),'-e',(Join-Path $repoRoot 'services/signal'))
    $s4Python=Ensure-Venv 'v03-s4' @('-r',(Join-Path $repoRoot 'services/evaluation/requirements-test.lock'),'-e',(Join-Path $repoRoot 'services/evaluation'))
    foreach ($years in @(1,3)) { foreach ($symbols in @(100,500,1000)) { foreach ($pattern in @('simple','nested')) {
        Invoke-QAStep "S2 $pattern benchmark ($symbols symbols, $years years)" "benchmark-s2-$pattern-$symbols-$years" $s2Python @('tests/benchmarks/expression_kernel.py','--symbols',"$symbols",'--years',"$years",'--pattern',$pattern) (Join-Path $repoRoot 'services/signal')
    } } }
    foreach ($years in @(1,3)) { foreach ($symbols in @(100,500,1000)) {
        Invoke-QAStep "S4 forward kernel benchmark ($symbols symbols, $years years)" "benchmark-s4-$symbols-$years" $s4Python @('tests/benchmarks/forward_kernel.py','--symbols',"$symbols",'--years',"$years") (Join-Path $repoRoot 'services/evaluation')
    } }
}

if ($IncludeDisposable) {
    $s1Python=Ensure-Venv 'v03-s1' @('-e',"$repoRoot/services/market-data[test,yahoo]")
    $s2Python=Ensure-Venv 'v03-s2' @('-r',(Join-Path $repoRoot 'services/signal/requirements.lock'),'-e',(Join-Path $repoRoot 'services/signal'))
    $s4Python=Ensure-Venv 'v03-s4' @('-r',(Join-Path $repoRoot 'services/evaluation/requirements-test.lock'),'-e',(Join-Path $repoRoot 'services/evaluation'))
    $qaEnvironment=@{
        QA_S1_ADMIN_PASSWORD=(New-QAPassword); QA_S1_RUNTIME_PASSWORD=(New-QAPassword); QA_S1_SIGNAL_PASSWORD=(New-QAPassword)
        QA_S1_BACKTEST_PASSWORD=(New-QAPassword); QA_S1_EVALUATION_PASSWORD=(New-QAPassword); QA_S1_COORDINATOR_PASSWORD=(New-QAPassword)
        QA_S2_ADMIN_PASSWORD=(New-QAPassword); QA_S2_MARKET_PASSWORD=(New-QAPassword); QA_S2_RUNTIME_PASSWORD=(New-QAPassword)
        QA_S2_BACKTEST_PASSWORD=(New-QAPassword); QA_S2_CONSUMER_PASSWORD=(New-QAPassword); QA_S2_COORDINATOR_PASSWORD=(New-QAPassword)
        QA_S4_ADMIN_PASSWORD=(New-QAPassword)
    }
    $savedQa=@{}
    foreach ($key in $qaEnvironment.Keys) { $savedQa[$key]=[Environment]::GetEnvironmentVariable($key,'Process'); [Environment]::SetEnvironmentVariable($key,$qaEnvironment[$key],'Process') }
    Push-Location $repoRoot
    try {
        docker compose -f compose.qa.yaml --project-name metastock-quant-engine-v03-qa down --remove-orphans | Out-Host
        docker compose -f compose.qa.yaml --project-name metastock-quant-engine-v03-qa up -d --wait
        if ($LASTEXITCODE -ne 0) { throw 'Disposable PostgreSQL clusters did not become healthy.' }
        Invoke-QAStep 'S1 disposable incremental/correction/replay' 'disposable-s1' $s1Python @('-m','pytest','tests/integration/test_v03_disposable.py','-ra','-v',"--junitxml=$artifactRootPath/disposable-s1.xml") (Join-Path $repoRoot 'services/market-data') @{
            MARKET_V03_DISPOSABLE_DSN="postgresql://market_runtime:$($qaEnvironment.QA_S1_RUNTIME_PASSWORD)@127.0.0.1:55433/market_v03_test"
        }
        Invoke-QAStep 'S2 disposable PostgreSQL and replay' 'disposable-s2' $s2Python @('-m','pytest','tests/integration','-ra','-v',"--junitxml=$artifactRootPath/disposable-s2.xml") (Join-Path $repoRoot 'services/signal') @{
            SIGNAL_TEST_RUNTIME_DSN="postgresql://signal_runtime:$($qaEnvironment.QA_S2_RUNTIME_PASSWORD)@127.0.0.1:55434/signal_test"
            SIGNAL_TEST_CONSUMER_DSN="postgresql://evaluation_runtime:$($qaEnvironment.QA_S2_CONSUMER_PASSWORD)@127.0.0.1:55434/signal_test"
        }
        Invoke-QAStep 'S4 disposable PostgreSQL and numerical parity' 'disposable-s4' $s4Python @('-m','pytest','tests/integration/test_postgres.py','-ra','-v',"--junitxml=$artifactRootPath/disposable-s4.xml") (Join-Path $repoRoot 'services/evaluation') @{
            EVALUATION_TEST_ADMIN_DSN="postgresql://postgres:$($qaEnvironment.QA_S4_ADMIN_PASSWORD)@127.0.0.1:55435/evaluation_v03_test"
        }
    }
    finally {
        if (-not $KeepDisposable) { docker compose -f compose.qa.yaml --project-name metastock-quant-engine-v03-qa down --remove-orphans | Out-Host }
        Pop-Location
        foreach ($key in $qaEnvironment.Keys) { [Environment]::SetEnvironmentVariable($key,$savedQa[$key],'Process') }
    }
}

if ($failures.Count -gt 0) { Write-Error ("QA failures: " + ($failures -join ', ')); exit 1 }
Write-Host "`nAll requested QA steps passed. Evidence: $artifactRootPath"
