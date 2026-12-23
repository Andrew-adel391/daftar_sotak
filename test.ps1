<#
.SYNOPSIS
    Builds and runs the full Daftar Sotak (Odoo 19 + pgvector) test suite on Windows Docker Desktop.
    Saves full output to test_log.txt and fails loudly if 0 tests run or any test fails.
#>
[CmdletBinding()]
param(
    [switch]$SkipBuild,
    [string]$TestDb = "daftar_sotak_test"
)

$ErrorActionPreference = "Stop"
$LogFile = Join-Path $PSScriptRoot "test_log.txt"
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Write-Log {
    param([string]$Message)
    Write-Host $Message
    [System.IO.File]::AppendAllText($LogFile, ($Message + [Environment]::NewLine), $Utf8NoBom)
}

# Reset log file
[System.IO.File]::WriteAllText($LogFile, "=== Daftar Sotak Test Run: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') ===`n", $Utf8NoBom)

# 1. Ensure .env exists (copy from .env.example if missing)
$EnvPath = Join-Path $PSScriptRoot ".env"
$EnvExamplePath = Join-Path $PSScriptRoot ".env.example"
if (-not (Test-Path $EnvPath)) {
    if (Test-Path $EnvExamplePath) {
        Copy-Item $EnvExamplePath $EnvPath
        Write-Log "[INFO] Created .env from .env.example"
    } else {
        throw ".env and .env.example are both missing."
    }
}

# Load POSTGRES credentials from .env (with safe defaults)
$PgUser = "odoo"
$PgPass = "odoo_dev_password_change_me"
Get-Content $EnvPath | ForEach-Object {
    if ($_ -match '^POSTGRES_USER=(.+)$') { $PgUser = $Matches[1].Trim() }
    if ($_ -match '^POSTGRES_PASSWORD=(.+)$') { $PgPass = $Matches[1].Trim() }
}

Push-Location $PSScriptRoot
try {
    # 2. Build Docker image
    if (-not $SkipBuild) {
        Write-Log "[STEP 1/5] Building Docker image (docker compose build odoo)..."
        $buildOut = & docker compose build odoo 2>&1 | Out-String
        [System.IO.File]::AppendAllText($LogFile, $buildOut, $Utf8NoBom)
        if ($LASTEXITCODE -ne 0) {
            throw "Docker build failed (exit code $LASTEXITCODE). See test_log.txt."
        }
    }

    # 3. Start PostgreSQL + pgvector container
    Write-Log "[STEP 2/5] Starting PostgreSQL (pgvector) service..."
    $upOut = & docker compose up -d db 2>&1 | Out-String
    [System.IO.File]::AppendAllText($LogFile, $upOut, $Utf8NoBom)
    if ($LASTEXITCODE -ne 0) {
        throw "Failed to start db container. See test_log.txt."
    }

    # Wait for PostgreSQL readiness
    $ready = $false
    for ($i = 0; $i -lt 30; $i++) {
        & docker compose exec -T db pg_isready -U $PgUser | Out-Null
        if ($LASTEXITCODE -eq 0) {
            $ready = $true
            break
        }
        Start-Sleep -Seconds 2
    }
    if (-not $ready) {
        throw "PostgreSQL did not become ready in time."
    }

    # 4. Recreate clean test database with pgvector extension
    Write-Log "[STEP 3/5] Recreating clean test DB '$TestDb' with pgvector..."
    & docker compose exec -T db psql -U $PgUser -d postgres -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$TestDb' AND pid <> pg_backend_pid();" | Out-Null
    & docker compose exec -T db psql -U $PgUser -d postgres -c "DROP DATABASE IF EXISTS $TestDb;" | Out-Null
    & docker compose exec -T db psql -U $PgUser -d postgres -c "CREATE DATABASE $TestDb OWNER $PgUser;" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to create test database $TestDb." }
    & docker compose exec -T db psql -U $PgUser -d $TestDb -c "CREATE EXTENSION IF NOT EXISTS vector;" | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Failed to enable pgvector extension." }

    # 5. Run static syntax + XML validation + offline voice eval inside Odoo container
    Write-Log "[STEP 4/5] Running static checks & offline Egyptian Arabic voice eval..."
    $step4Cmd = @'
python3 -m compileall -q /mnt/extra-addons/daftar_sotak && \
python3 -c "import pathlib, xml.etree.ElementTree as ET; [ET.parse(f) for f in pathlib.Path('/mnt/extra-addons/daftar_sotak').rglob('*.xml')]" && \
python3 /eval/run_audio_eval.py --offline
'@
    $evalOut = & docker compose run --rm -T --no-deps -v "${PSScriptRoot}/eval:/eval:ro" odoo bash -lc $step4Cmd 2>&1 | Out-String
    Write-Host $evalOut
    [System.IO.File]::AppendAllText($LogFile, $evalOut, $Utf8NoBom)
    if ($LASTEXITCODE -ne 0) {
        throw "Static checks or offline voice eval failed. See test_log.txt."
    }

    # 6. Run Odoo 19 module install + full daftar_sotak test suite
    Write-Log "[STEP 5/5] Running Odoo 19 test suite (--test-tags=/daftar_sotak --with-demo)..."
    $odooCmd = @(
        "compose", "run", "--rm", "-T",
        "-e", "HOST=db",
        "-e", "PORT=5432",
        "-e", "USER=$PgUser",
        "-e", "PASSWORD=$PgPass",
        "-e", "PGHOST=db",
        "-e", "PGPORT=5432",
        "-e", "PGUSER=$PgUser",
        "-e", "PGPASSWORD=$PgPass",
        "-e", "GEMINI_API_KEY=",
        "odoo",
        "odoo", "-c", "/etc/odoo/odoo.conf",
        "-d", $TestDb,
        "-i", "daftar_sotak",
        "--with-demo",
        "--test-tags=/daftar_sotak",
        "--stop-after-init",
        "--log-level=test"
    )
    $odooOut = & docker @odooCmd 2>&1 | Out-String
    Write-Host $odooOut
    [System.IO.File]::AppendAllText($LogFile, $odooOut, $Utf8NoBom)
    $odooExit = $LASTEXITCODE

    # Parse Odoo test execution counts so 0 tests executed ALWAYS fails
    $summaryMatch = [regex]::Match($odooOut, '(\d+)\s+tests?\s+run,\s+(\d+)\s+failed,\s+(\d+)\s+error', 'IgnoreCase')
    $startedMatches = [regex]::Matches($odooOut, 'Starting\s+Test\w+\.\w+')
    $hasFailTrace = [regex]::IsMatch($odooOut, '(?m)(FAIL:|ERROR:\s+Test)')

    $ranCount = 0
    $failedCount = 0
    $errorCount = 0

    if ($summaryMatch.Success) {
        $ranCount = [int]$summaryMatch.Groups[1].Value
        $failedCount = [int]$summaryMatch.Groups[2].Value
        $errorCount = [int]$summaryMatch.Groups[3].Value
    } else {
        $ranCount = $startedMatches.Count
    }

    Write-Log "------------------------------------------------------------"
    Write-Log "Odoo exit code : $odooExit"
    Write-Log "Tests executed : $ranCount"
    Write-Log "Tests failed   : $failedCount"
    Write-Log "Tests errored  : $errorCount"
    Write-Log "Log saved to   : $LogFile"
    Write-Log "------------------------------------------------------------"

    if ($odooExit -ne 0 -or $ranCount -eq 0 -or $failedCount -gt 0 -or $errorCount -gt 0 -or $hasFailTrace) {
        Write-Log "[RESULT] FAIL - See test_log.txt for details."
        exit 1
    }

    Write-Log "[RESULT] PASS - All Daftar Sotak checks and Odoo 19 tests succeeded!"
    exit 0
}
finally {
    Pop-Location
}
