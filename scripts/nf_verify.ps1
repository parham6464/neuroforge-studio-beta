param(
    [string]$Label = 'studio-gate',
    [string]$TestCmd = ''
)

# NeuroForge Quality Gate for this repo.
#
# The gate's static scan reads every text file under the project root. The unpacked build outputs
# (release/win-unpacked/resources/runtime/_internal and runtime-dist/.../_internal) contain third-party
# libraries whose source triggers false "private key"/"hard-coded credential" findings, so they are moved
# aside for the duration of the run and restored afterwards.
#
# By default the backend test suite runs as the gate test command. Pass -TestCmd to run a focused
# real test command instead (for example one of the Playwright browser verification scripts).
# Localhost URLs are intentionally not passed to NeuroForge's network smoke check: the hardened v2
# trust boundary blocks local/internal hosts there; browser verification is done by the Playwright scripts.

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
$hold = Join-Path (Split-Path $root -Parent) 'nf-verify-hold'
$py = Join-Path $root '.venv\Scripts\python.exe'
$nfpy = $env:NEUROFORGE_CLI_PYTHON
if (-not $nfpy) { $nfpy = $py }

$moved = @()
try {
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

    # NeuroForge v2 Trust only auto-allows test/lint commands that start with a known tool pattern
    # (python -m pytest / pytest / ruff / ...); put the project's virtualenv first on PATH so the
    # unquoted `python` / `ruff` entry points resolve to this project's environment.
    $env:PATH = (Join-Path $root '.venv\Scripts') + ';' + $env:PATH
    if (-not $TestCmd) {
        $TestCmd = "python -m pytest backend/tests -q"
    }
    $lintCmd = "ruff check backend/studio_backend backend/tests scripts packaging"
    & $nfpy -X utf8 -m neuroforge verify --json --project $root --label $Label --test-cmd $TestCmd --lint-cmd $lintCmd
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
}
