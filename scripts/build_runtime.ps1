param(
    [string]$NeuroForgeSource = $(if ($env:NEUROFORGE_SOURCE) { $env:NEUROFORGE_SOURCE } else { '' }),
    [switch]$SkipInstall
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

if (-not $NeuroForgeSource) {
    $candidate = Join-Path (Split-Path $root -Parent) 'NeuroForge-v2'
    if (Test-Path $candidate) { $NeuroForgeSource = $candidate }
}
if (-not $NeuroForgeSource -or -not (Test-Path (Join-Path $NeuroForgeSource 'src\neuroforge'))) {
    throw "NeuroForge source not found. Pass -NeuroForgeSource <path> or set NEUROFORGE_SOURCE. It must contain src\neuroforge."
}
$NeuroForgeSource = (Resolve-Path $NeuroForgeSource).Path
$env:NEUROFORGE_SOURCE = $NeuroForgeSource
$venv = Join-Path $root '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path $py)) {
    $basePython = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $basePython) { throw 'Python 3.11+ is required to build the runtime. Install Python or create .venv first.' }
    & $basePython -m venv $venv
    if ($LASTEXITCODE -ne 0) { throw 'Failed to create .venv' }
}
if (-not $SkipInstall) {
    Write-Host "[build_runtime] Installing backend dependencies..."
    & $py -m pip install --disable-pip-version-check --quiet -r (Join-Path $root 'backend\requirements-dev.txt')
    if ($LASTEXITCODE -ne 0) { throw 'Backend dependency install failed' }
    Write-Host "[build_runtime] Installing NeuroForge from $NeuroForgeSource (not copied into the repo)..."
    & $py -m pip install --disable-pip-version-check --quiet $NeuroForgeSource
    if ($LASTEXITCODE -ne 0) { throw 'NeuroForge source install failed' }
}
$version = & $py -c "import neuroforge; print(neuroforge.__version__)"
if ($LASTEXITCODE -ne 0) { throw 'Could not import NeuroForge in the build venv' }
Write-Host "[build_runtime] NeuroForge $version from $NeuroForgeSource"
# Stage bundled faster-whisper models (base = fast default, small = higher accuracy) so the frozen runtime is self-contained.
foreach ($modelName in @('base', 'small')) {
    $modelDir = Join-Path $root "runtime\models\faster-whisper-$modelName"
    if (-not (Test-Path (Join-Path $modelDir 'model.bin'))) {
        $srcModel = [Environment]::GetEnvironmentVariable("STUDIO_WHISPER_${modelName}_SOURCE")
        if (-not $srcModel) {
            foreach ($rootCache in @((Join-Path $env:USERPROFILE ".cache\huggingface"), (Join-Path $env:LOCALAPPDATA "huggingface"))) {
                $snap = Join-Path $rootCache "models--Systran--faster-whisper-$modelName\snapshots"
                if (Test-Path $snap) {
                    $latest = Get-ChildItem $snap -Directory | Select-Object -First 1
                    if ($latest) { $srcModel = $latest.FullName; break }
                }
            }
        }
        New-Item -ItemType Directory -Force -Path $modelDir | Out-Null
        if ($srcModel -and (Test-Path (Join-Path $srcModel 'model.bin'))) {
            Write-Host "[build_runtime] Staging faster-whisper-$modelName model from $srcModel"
            Copy-Item (Join-Path $srcModel 'model.bin') $modelDir -Force
            foreach ($f in @('config.json','tokenizer.json','vocabulary.txt','preprocessor_config.json')) {
                $srcF = Join-Path $srcModel $f
                if (Test-Path $srcF) { Copy-Item $srcF $modelDir -Force }
            }
        } else {
            Write-Host "[build_runtime] Downloading faster-whisper-$modelName model (Hugging Face)..."
            $base = "https://huggingface.co/Systran/faster-whisper-$modelName/resolve/main"
            foreach ($f in @('config.json','tokenizer.json','vocabulary.txt','model.bin')) {
                Invoke-WebRequest -Uri "$base/$f" -OutFile (Join-Path $modelDir $f) -UseBasicParsing
            }
        }
    }
    $modelSizeMb = [math]::Round(((Get-ChildItem $modelDir -File | Measure-Object Length -Sum).Sum) / 1MB, 1)
    Write-Host "[build_runtime] Bundled faster-whisper-$modelName model staged ($modelSizeMb MB)"
}
if (Test-Path (Join-Path $root 'runtime-dist')) { Remove-Item -Recurse -Force (Join-Path $root 'runtime-dist') }
if (Test-Path (Join-Path $root 'build\pyinstaller')) { Remove-Item -Recurse -Force (Join-Path $root 'build\pyinstaller') }
& $py -m PyInstaller --noconfirm --clean --distpath (Join-Path $root 'runtime-dist') --workpath (Join-Path $root 'build\pyinstaller') (Join-Path $root 'packaging\runtime.spec')
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller runtime build failed' }
$exe = Join-Path $root 'runtime-dist\neuroforge-studio-runtime\neuroforge-studio-runtime.exe'
if (-not (Test-Path $exe)) { $exe = Join-Path $root 'runtime-dist\neuroforge-studio-runtime.exe' }
if (-not (Test-Path $exe)) { throw "Runtime exe was not produced: $exe" }
$sizeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host "[build_runtime] Built $exe ($sizeMb MB)"
$frozenVersion = & $exe version
if ($LASTEXITCODE -ne 0) { throw 'Frozen runtime version check failed' }
Write-Host "[build_runtime] Frozen runtime version: $frozenVersion"
$assist = & $exe cli assist --json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or -not $assist.identity) { throw 'Frozen runtime NeuroForge assist check failed' }
Write-Host "[build_runtime] Frozen engine identity: $($assist.identity) / $($assist.cognitive_sovereignty)"
$lock = Get-Content (Join-Path $root 'runtime\runtime.lock.json') -Raw | ConvertFrom-Json
if ($lock.version -ne $version) { Write-Warning "runtime.lock.json version ($($lock.version)) differs from bundled NeuroForge version ($version)." }
Write-Host '[build_runtime] Done.'
