$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
& '.\.venv\Scripts\python.exe' -m pip install --target .gpu-packages --upgrade --no-deps -r audio/requirements-gpu.txt
if ($LASTEXITCODE -ne 0) { throw 'Installation GPU interrompue.' }
& '.\.venv\Scripts\python.exe' -c 'import sys; sys.path.insert(0, ".gpu-packages"); import torch, torchaudio; from pyannote.audio import Pipeline; assert torch.cuda.is_available(); assert hasattr(torchaudio.functional, "forced_align"); import json; from pathlib import Path; Path(".gpu-packages/ready.json").write_text(json.dumps({"torch":torch.__version__,"cuda":torch.version.cuda}), encoding="utf-8"); print(torch.cuda.get_device_name(0))'
if ($LASTEXITCODE -ne 0) { throw 'Vérification GPU échouée. Le moteur CPU reste disponible.' }
