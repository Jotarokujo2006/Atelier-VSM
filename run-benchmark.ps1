param([ValidateSet('development', 'validation', 'both')][string]$Split = 'both',
      [string]$Cases = 'tests/benchmark_reunions_v1.json',
      [string]$Output = 'instance/benchmark-reunions-v1')
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$taskRuntime = Join-Path (Split-Path $PSScriptRoot) '.runtime-ollama'
$env:OLLAMA_MODELS = Join-Path $taskRuntime 'models'
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
$taskLogs = Join-Path $PSScriptRoot 'instance/benchmark-reunions-v1'
New-Item -ItemType Directory -Force -Path $taskLogs | Out-Null
try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' } catch {
    $taskProfile = $env:USERPROFILE
    try {
        $env:USERPROFILE = $taskRuntime
        Start-Process -FilePath (Join-Path $taskRuntime 'ollama.exe') -ArgumentList 'serve' -WindowStyle Hidden -RedirectStandardOutput (Join-Path $taskLogs 'ollama-out.log') -RedirectStandardError (Join-Path $taskLogs 'ollama-error.log')
    } finally { $env:USERPROFILE = $taskProfile }
    $taskReady = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Seconds 1
        try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'; $taskReady = $true; break } catch {}
    }
    if (!$taskReady) { throw 'Ollama did not start. See instance/benchmark-reunions-v1/ollama-error.log.' }
}
if ($Split -in @('both', 'development')) {
    & '.\.venv\Scripts\python.exe' benchmark_reunions.py --split development --cases $Cases --output $Output
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($Split -in @('both', 'validation')) {
    & '.\.venv\Scripts\python.exe' benchmark_reunions.py --split validation --cases $Cases --output $Output
    exit $LASTEXITCODE
}
