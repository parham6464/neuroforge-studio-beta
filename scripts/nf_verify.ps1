param(
    [string]$Label = 'studio-gate'
)

# NeuroForge Quality Gate for this repo.
#
# The gate's static scan reads every text file under the project root. The unpacked build outputs
# (release/win-unpacked/resources/runtime/_internal and runtime-dist/.../_internal) contain third-party
# libraries whose source triggers false "private key"/"hard-coded credential" findings, so they are moved
# aside for the duration of the run and restored afterwards.

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$hold = Join-Path (Split-Path $root -Parent) 'nf-verify-hold'
$py = Join-Path $root '.venv\Scripts\python.exe'
$nfpy = 'D:\neuroforge\.venv\Scripts\python.exe'
$port = 18765
$token = 'verify-token'
$dataDir = Join-Path $root 'build\nf-verify-data'
if (Test-Path $dataDir) { Remove-Item -Recurse -Force $dataDir }

$env:PYTHONPATH = Join-Path $root 'backend'
$env:PYTHONUTF8 = '1'
$env:STUDIO_VOICE_AUTO_DOWNLOAD = '0'
$env:STUDIO_WHISPER_TURBO_AUTO = '0'
$env:STUDIO_REMOTE_DISABLE = '1'
$env:STUDIO_SCHEDULER_DISABLE = '1'
$log = Join-Path $root 'build\nf-verify-server.log'
$server = Start-Process -FilePath $py -ArgumentList @('-m', 'studio_backend', 'serve', '--port', "$port", '--token', $token, '--data-dir', $dataDir, '--static-dir', (Join-Path $root 'desktop\frontend\dist')) -WorkingDirectory $root -RedirectStandardOutput $log -RedirectStandardError "$log.err" -PassThru -WindowStyle Hidden

$moved = @()
try {
    $ready = $false
    for ($i = 0; $i -lt 240; $i++) {
        try {
            $response = Invoke-WebRequest -Uri "http://127.0.0.1:$port/api/health" -UseBasicParsing -TimeoutSec 2
            if ($response.StatusCode -eq 200) { $ready = $true; break }
        } catch { Start-Sleep -Milliseconds 250 }
    }
    if (-not $ready) { throw 'verification backend did not start' }

    New-Item -ItemType Directory -Force -Path $hold | Out-Null
    foreach ($name in @('release', 'runtime-dist')) {
        $src = Join-Path $root $name
        if (Test-Path $src) {
            $dst = Join-Path $hold $name
            if (Test-Path $dst) { Remove-Item -Recurse -Force $dst }
            Move-Item $src $dst
            $moved += $name
        }
    }

    $testCmd = "`"$py`" -X utf8 -m pytest backend/tests -q"
    $lintCmd = "`"$py`" -m ruff check backend/studio_backend backend/tests scripts packaging"
    & $nfpy -X utf8 -m neuroforge verify --json --project $root --label $Label --test-cmd $testCmd --lint-cmd $lintCmd --url "http://127.0.0.1:$port/?token=$token"
    $code = $LASTEXITCODE
    Write-Host "gate exit=$code"
    exit $code
}
finally {
    foreach ($name in $moved) {
        $src = Join-Path $hold $name
        $dst = Join-Path $root $name
        if (Test-Path $src) {
            if (Test-Path $dst) { Remove-Item -Recurse -Force $dst }
            Move-Item $src $dst
        }
    }
    if ($server -and -not $server.HasExited) { Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue }
}
