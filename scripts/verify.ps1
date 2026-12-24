param(
    [switch]$SkipUi,
    [switch]$SkipInstaller,
    [switch]$SkipFrontendBuild
)

$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$evidenceDir = Join-Path $root 'docs\evidence'
$buildDir = Join-Path $root 'build'
New-Item -ItemType Directory -Force -Path $evidenceDir, $buildDir | Out-Null
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw 'Project .venv is missing. Run scripts\build_runtime.ps1 first.' }
$summary = [ordered]@{ started_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ'); steps = [ordered]@{}; ok = $false }
$failed = @()

function Invoke-Step {
    param([string]$Name, [scriptblock]$Body, [string]$LogName)
    Write-Host "[verify] $Name ..."
    $log = Join-Path $buildDir ("verify-{0}.log" -f $LogName)
    $started = Get-Date
    $previousErrorAction = $ErrorActionPreference
    try {
        # Windows PowerShell 5.1 turns redirected native stderr (e.g. npm's
        # chunk-size warning) into a terminating ErrorRecord under 'Stop'.
        $ErrorActionPreference = 'Continue'
        & $Body *> $log
        $code = $LASTEXITCODE
        if ($null -eq $code) { $code = 0 }
    } catch {
        $_ | Out-String | Add-Content -Path $log
        $code = 1
    } finally {
        $ErrorActionPreference = $previousErrorAction
    }
    $seconds = [math]::Round(((Get-Date) - $started).TotalSeconds, 1)
    $summary.steps[$Name] = [ordered]@{ exit_code = $code; seconds = $seconds; log = "build/verify-$LogName.log" }
    if ($code -ne 0) { $script:failed += $Name; Write-Host "[verify] $Name FAILED (exit $code)" } else { Write-Host "[verify] $Name passed ($seconds s)" }
}

Invoke-Step -Name 'backend_tests' -LogName 'backend-tests' -Body { & $py -m pytest backend/tests -q }
Invoke-Step -Name 'python_lint' -LogName 'ruff' -Body { & $py -m ruff check backend scripts packaging }
if (-not $SkipFrontendBuild) {
    Invoke-Step -Name 'frontend_build' -LogName 'frontend-build' -Body {
        npm --prefix desktop/frontend run build
        if ($LASTEXITCODE -ne 0) { throw "frontend build failed ($LASTEXITCODE)" }
        npm --prefix desktop/mobile run build
        if ($LASTEXITCODE -ne 0) { throw "mobile PWA build failed ($LASTEXITCODE)" }
        $mobileDest = Join-Path $root 'desktop\frontend\dist\mobile'
        if (Test-Path $mobileDest) { Remove-Item -Recurse -Force $mobileDest }
        Copy-Item -Recurse (Join-Path $root 'desktop\mobile\dist') $mobileDest
    }
}
Invoke-Step -Name 'runtime_verify' -LogName 'runtime-verify' -Body { & $py -X utf8 scripts/verify_runtime.py }
Invoke-Step -Name 'voice_live_verify' -LogName 'voice-live-verify' -Body { & $py -X utf8 scripts/verify_voice.py }

$playwrightPython = $env:STUDIO_PLAYWRIGHT_PYTHON
if (-not $playwrightPython) {
    if (Test-Path 'D:\neuroforge\.venv\Scripts\python.exe') { $playwrightPython = 'D:\neuroforge\.venv\Scripts\python.exe' } else { $playwrightPython = $py }
}
if (-not $SkipUi) {
    Invoke-Step -Name 'ui_browser_verify' -LogName 'ui-verify' -Body { & $playwrightPython -X utf8 scripts/ui_verify.py }
    Invoke-Step -Name 'ui_v3_browser_verify' -LogName 'ui-verify-v3' -Body { & $playwrightPython -X utf8 scripts/ui_verify_v3.py }
    Invoke-Step -Name 'ui_upgrade_browser_verify' -LogName 'ui-verify-upgrade' -Body { & $playwrightPython -X utf8 scripts/ui_verify_upgrade.py }
}
if (-not $SkipUi) {
    Invoke-Step -Name 'mobile_live_verify' -LogName 'mobile-live-verify' -Body { & $playwrightPython -X utf8 scripts/verify_mobile.py }
    Invoke-Step -Name 'electron_browser_verify' -LogName 'electron-browser-verify' -Body { & $py -X utf8 scripts/verify_electron_browser.py }
}

if (-not $SkipInstaller) {
    $installer = Join-Path $root 'release\NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe'
    if (-not (Test-Path $installer)) {
        $summary.steps['installer'] = [ordered]@{ exit_code = 1; error = "Installer not found: $installer" }
        $failed += 'installer'
    } else {
        $hash = (Get-FileHash -Algorithm SHA256 $installer).Hash.ToLower()
        $size = (Get-Item $installer).Length
        @("$hash  NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe") | Set-Content -Encoding ascii (Join-Path $root 'release\SHA256SUMS.txt')
        $summary.steps['installer_artifact'] = [ordered]@{ exit_code = 0; file = 'release/NeuroForge-Studio-Beta-Setup-2.0.0-beta.1.exe'; size_bytes = $size; sha256 = $hash }
        $installDir = Join-Path $buildDir 'installed-test-beta'
        if (Test-Path $installDir) { Remove-Item -Recurse -Force $installDir }
        $started = Get-Date
        $install = Start-Process -FilePath $installer -ArgumentList '/S', "/D=$installDir" -PassThru -Wait
        $smokeOut = Join-Path $buildDir 'installed-smoke.json'
        if (Test-Path $smokeOut) { Remove-Item -Force $smokeOut }
        $exe = Join-Path $installDir 'NeuroForge Studio Beta.exe'
        $smokeOk = $false
        if ($install.ExitCode -eq 0 -and -not (Test-Path $exe)) {
            # NSIS upgrades an existing per-user install in place even when /D is
            # supplied. Fall back to that registered install for the smoke test.
            $uninstallEntry = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\*' -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -eq 'NeuroForge Studio Beta' -and $_.UninstallString } | Select-Object -First 1
            if ($uninstallEntry -and $uninstallEntry.UninstallString -match '^"([^"]+)"') {
                $candidateExe = Join-Path (Split-Path $Matches[1] -Parent) 'NeuroForge Studio Beta.exe'
                if (Test-Path $candidateExe) { $exe = $candidateExe }
            }
        }
        if ($install.ExitCode -eq 0 -and (Test-Path $exe)) {
            $smoke = Start-Process -FilePath $exe -ArgumentList '--smoke', "--smoke-output=$smokeOut" -PassThru -Wait
            if ($smoke.ExitCode -eq 0 -and (Test-Path $smokeOut)) {
                $json = Get-Content $smokeOut -Raw | ConvertFrom-Json
                $smokeOk = [bool]$json.ok -and $json.runtime.mode -eq 'bundled-runtime'
            }
        }
        $reportedExe = if ($exe.StartsWith($root, [System.StringComparison]::OrdinalIgnoreCase)) { $exe.Substring($root.Length).TrimStart('\').Replace('\', '/') } else { $exe }
        $code = if ($install.ExitCode -eq 0 -and $smokeOk) { 0 } else { 1 }
        $summary.steps['installer_silent_install_and_smoke'] = [ordered]@{ exit_code = $code; seconds = [math]::Round(((Get-Date) - $started).TotalSeconds, 1); installed_exe = $reportedExe; smoke_ok = $smokeOk }
        if ($code -ne 0) { $failed += 'installer_silent_install_and_smoke' }
    }
}

$summary.finished_at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
$summary.failed = $failed
$summary.ok = ($failed.Count -eq 0)
$summary | ConvertTo-Json -Depth 8 | Set-Content -Encoding utf8 (Join-Path $evidenceDir 'verify-summary.json')
Write-Host ("[verify] RESULT: " + $(if ($summary.ok) { 'PASS' } else { 'FAIL: ' + ($failed -join ', ') }))
if (-not $summary.ok) { exit 1 }
