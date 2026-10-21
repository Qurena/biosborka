param(
    [ValidateSet('start', 'stop', 'status')][string]$Action = 'status',
    [int]$ContextTokens = 0,
    [ValidatePattern('^(auto|all|[0-9]+)$')][string]$GpuLayers = 'auto'
)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$serverPath = Join-Path $projectRoot 'data/tools/llama-b11669/llama-server.exe'
$modelPath = Join-Path $projectRoot 'data/models/gemma4-q4/gemma-4-26B_q4_0-it.gguf'
$logRoot = Join-Path $projectRoot 'data/logs'
$pidFile = Join-Path $logRoot 'rag-llm.pid'
$serverProcess = $null
if (Test-Path -LiteralPath $pidFile) {
    $serverId = [int](Get-Content -LiteralPath $pidFile -Raw)
    $serverProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $serverId"
    if ($serverProcess -and ($serverProcess.ExecutablePath -ne $serverPath -or
        -not $serverProcess.CommandLine.Contains($modelPath))) {
        throw 'PID belongs to a different process; refusing to manage it.'
    }
}
if ($Action -eq 'stop') {
    if ($serverProcess) {
        Stop-Process -Id $serverProcess.ProcessId
        Wait-Process -Id $serverProcess.ProcessId -Timeout 20 -ErrorAction SilentlyContinue
    }
    if (Test-Path -LiteralPath $pidFile) { Remove-Item -LiteralPath $pidFile }
    Write-Output 'Local RAG LLM stopped.'
    exit
}
if ($Action -eq 'start' -and -not $serverProcess) {
    if ($ContextTokens -lt 256) {
        throw 'Specify -ContextTokens from the measured context plan; use 256 for tokenization-only planning, then restart with the calculated budget.'
    }
    if (-not (Test-Path -LiteralPath $serverPath) -or -not (Test-Path -LiteralPath $modelPath)) {
        throw 'Pinned llama.cpp build or verified Gemma Q4 weights are missing; see docs/rag-experiments.md.'
    }
    New-Item -ItemType Directory -Path $logRoot -Force | Out-Null
    $serverArgs = @('-m', ('"' + $modelPath + '"'), '--host', '127.0.0.1', '--port', '8081',
        '--alias', 'google/gemma-4-26b-a4b-it', '-c', [string]$ContextTokens,
        '--no-context-shift', '-np', '1', '-t', '12',
        '-ngl', $GpuLayers, '--fit', $(if ($GpuLayers -eq 'auto') { 'on' } else { 'off' }),
        '--fit-target', '2048', '-ub', '256',
        '--reasoning', 'off', '--reasoning-budget', '0')
    $started = Start-Process -FilePath $serverPath -ArgumentList $serverArgs -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logRoot 'rag-llm.out.log') `
        -RedirectStandardError (Join-Path $logRoot 'rag-llm.err.log')
    Set-Content -LiteralPath $pidFile -Value $started.Id
    @{ context_tokens = $ContextTokens; gpu_layers = $GpuLayers; pid = $started.Id;
       model = 'google/gemma-4-26b-a4b-it'; build = 'llama.cpp b11669' } |
        ConvertTo-Json | Set-Content -LiteralPath (Join-Path $logRoot 'rag-llm-config.json')
    Write-Output "Local RAG LLM starting, PID $($started.Id)."
}
try {
    $health = Invoke-RestMethod 'http://127.0.0.1:8081/health' -TimeoutSec 3
    Write-Output ($health | ConvertTo-Json -Compress)
} catch {
    Write-Output 'Not ready. Inspect data/logs/rag-llm.err.log.'
}
