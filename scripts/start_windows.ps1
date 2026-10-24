param([int]$ApiPort = 8000)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pgRoot = Join-Path $env:LOCALAPPDATA 'alfahackaton'
$pgCtl = Join-Path $pgRoot 'postgresql-17\pgsql\bin\pg_ctl.exe'
$pgData = Join-Path $pgRoot 'pgdata17'
$python = Join-Path $projectRoot '.venv\Scripts\python.exe'
$runtimeDir = Join-Path $projectRoot 'data\runtime'

function Read-LocalHealth {
    $client = New-Object System.Net.WebClient
    $client.Proxy = $null
    try {
        return ($client.DownloadString("http://127.0.0.1:$ApiPort/health") | ConvertFrom-Json)
    }
    finally { $client.Dispose() }
}

Push-Location $projectRoot
try {
    if (!(Test-Path $pgCtl) -or !(Test-Path $pgData) -or !(Test-Path $python)) {
        throw 'Local PostgreSQL or .venv is missing. See docs/windows-local-run.md.'
    }
    if (!(Test-Path '.env')) { throw 'Missing local .env.' }
    New-Item -ItemType Directory -Path $runtimeDir -Force | Out-Null
    & $pgCtl -D $pgData status
    if ($LASTEXITCODE -ne 0) {
        & $pgCtl -D $pgData -l (Join-Path $pgRoot 'postgres.log') -w start
        if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL failed to start.' }
    }
    & $python -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Migration failed; API was not started.' }

    $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $ApiPort `
        -State Listen -ErrorAction SilentlyContinue
    if (!$listener) {
        Start-Process -FilePath $python -WorkingDirectory $projectRoot `
            -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port',"$ApiPort" `
            -WindowStyle Hidden -RedirectStandardOutput (Join-Path $runtimeDir 'api.stdout.log') `
            -RedirectStandardError (Join-Path $runtimeDir 'api.stderr.log') | Out-Null
    }
    $healthy = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        try {
            $health = Read-LocalHealth
            if ($health.status -eq 'ok' -and $health.database -eq 'ok') {
                $healthy = $true
                break
            }
        }
        catch { }
        Start-Sleep -Milliseconds 500
    }
    if (!$healthy) { throw "API health check failed. See $runtimeDir\api.stderr.log" }
    $listener = Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $ApiPort -State Listen
    $listener.OwningProcess | Set-Content (Join-Path $runtimeDir 'api.pid')
    Write-Output "API: http://127.0.0.1:$ApiPort/docs (PID $($listener.OwningProcess))"
    Write-Output 'Database: localhost:5433; /health: database=ok'
}
finally { Pop-Location }
