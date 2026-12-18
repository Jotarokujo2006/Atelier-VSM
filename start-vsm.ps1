param([switch]$Groq)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (!(Test-Path -LiteralPath $python)) {
    throw 'Environnement Python absent. Suivre la section Installation du README.md.'
}

function Start-AtelierOllama {
    $bundledRuntime = Join-Path (Split-Path $PSScriptRoot) '.runtime-ollama'
    $ollamaPath = Join-Path $bundledRuntime 'ollama.exe'
    $bundled = Test-Path -LiteralPath $ollamaPath
    if ($bundled) {
        if (!$env:OLLAMA_MODELS) { $env:OLLAMA_MODELS = Join-Path $bundledRuntime 'models' }
    } else {
        $installed = Get-Command ollama -ErrorAction SilentlyContinue
        if (!$installed) { throw 'Ollama est introuvable. Installer Ollama avant de démarrer.' }
        $ollamaPath = $installed.Source
    }
    $env:OLLAMA_HOST = '127.0.0.1:11434'
    $env:OLLAMA_MAX_LOADED_MODELS = '1'
    $env:OLLAMA_NUM_PARALLEL = '1'
    try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3 } catch {
        $originalProfile = $env:USERPROFILE
        try {
            if ($bundled) { $env:USERPROFILE = $bundledRuntime }
            Start-Process -FilePath $ollamaPath -ArgumentList 'serve' -WindowStyle Hidden -RedirectStandardOutput "$env:TEMP\vsm-ollama-out.log" -RedirectStandardError "$env:TEMP\vsm-ollama-error.log"
        } finally {
            $env:USERPROFILE = $originalProfile
        }
        $ready = $false
        for ($attempt = 0; $attempt -lt 30; $attempt++) {
            Start-Sleep -Seconds 1
            try { $null = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3; $ready = $true; break } catch {}
        }
        if (!$ready) { throw 'Le service Ollama ne démarre pas. Voir vsm-ollama-error.log dans le dossier temporaire.' }
    }
    $config = Get-Content (Join-Path $PSScriptRoot 'extraction_config.json') -Raw | ConvertFrom-Json
    $tags = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags' -TimeoutSec 3
    if ($config.model -notin $tags.models.name) {
        if ($Groq -or $env:GROQ_API_KEY) { throw "Modele local absent. Installer avec ollama pull $($config.model)." }
        & $ollamaPath pull $config.model
        if ($LASTEXITCODE -ne 0) { throw 'Téléchargement du modèle interrompu.' }
    }
}
try {
    Start-AtelierOllama
} catch {
    if (!$Groq -and !$env:GROQ_API_KEY) { throw }
    Write-Warning "Qwen indisponible. $($_.Exception.Message)"
}
$serverArgs = @('run')
if ($Groq) { $serverArgs += '--groq' }
& $python -X utf8 serveur.py @serverArgs
exit $LASTEXITCODE
