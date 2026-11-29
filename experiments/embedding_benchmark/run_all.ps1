$d = $PSScriptRoot
$env:PYTHONIOENCODING = "utf-8"
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = "1"
$models = if ($args.Count) { $args } else { @("granite-97m-r2", "rosberta", "granite-311m-r2", "harrier-270m", "gte-multilingual-base", "bge-m3", "me5-large-instruct", "arctic-l-v2", "qwen3-emb-0.6b", "harrier-0.6b", "embeddinggemma-2") }
New-Item -ItemType Directory -Force "$d\logs" | Out-Null
foreach ($m in $models) {
    "=== $m $(Get-Date -Format HH:mm:ss)"
    & "$d\.venv\Scripts\python.exe" "$d\bench.py" $m *> "$d\logs\$m.log"
    if ($LASTEXITCODE -ne 0) { "FAILED $m (see logs\$m.log)" } else { Get-Content "$d\logs\$m.log" | Select-String '^\{"model"' }
}
"=== done $(Get-Date -Format HH:mm:ss)"

