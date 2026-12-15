$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$ollamaPath = Join-Path (Split-Path $PSScriptRoot) '.runtime-ollama\ollama.exe'
if (!(Test-Path $ollamaPath)) {
    $installed = Get-Command ollama -ErrorAction SilentlyContinue
    if (!$installed) { throw 'Ollama est introuvable. Installer Ollama avant de démarrer.' }
    $ollamaPath = $installed.Source
}
$env:OLLAMA_MODELS = Join-Path (Split-Path $PSScriptRoot) '.runtime-ollama\models'
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_MAX_LOADED_MODELS = '1'
$env:OLLAMA_NUM_PARALLEL = '1'
try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' } catch {
    $originalProfile = $env:USERPROFILE
    $env:USERPROFILE = Split-Path $ollamaPath
    Start-Process -FilePath $ollamaPath -ArgumentList 'serve' -WindowStyle Hidden -RedirectStandardOutput "$env:TEMP\vsm-ollama-out.log" -RedirectStandardError "$env:TEMP\vsm-ollama-error.log"
    $env:USERPROFILE = $originalProfile
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        Start-Sleep -Seconds 1
        try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'; $ready = $true; break } catch {}
    }
    if (!$ready) { throw 'Le service Ollama ne démarre pas. Voir vsm-ollama-error.log dans le dossier temporaire.' }
}
$config = Get-Content (Join-Path $PSScriptRoot 'extraction_config.json') -Raw | ConvertFrom-Json
$tags = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'
if ($config.model -notin $tags.models.name) {
    & $ollamaPath pull $config.model
    if ($LASTEXITCODE -ne 0) { throw 'Téléchargement du modèle interrompu.' }
}
& '.\.venv\Scripts\python.exe' serveur.py run
