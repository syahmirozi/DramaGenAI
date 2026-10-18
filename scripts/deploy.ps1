# One-command CI/CD for DramaGenAI on this PC:
#   preflight -> (optional commit) -> deps -> tests -> build UI -> swap dist -> restart API -> verify -> tag
# A failed check stops before anything live changes. If the restarted API fails verification,
# the previous UI build is restored and the API restarted again (backend code stays as it is on disk).
#
#   deploy.cmd                                  (repo root; double-click works too)
#   powershell -ExecutionPolicy Bypass -File scripts\deploy.ps1 [options]
#
# Options:
#   -Message "text"   commit all uncommitted changes with this message before deploying
#   -RequireClean     abort if the working tree has uncommitted changes
#   -CheckOnly        CI only: deps + tests + build into a temp folder; no restart, no admin needed
#   -SkipTests        skip pytest (not recommended)
#   -Force            deploy even if a job is running (the restart cancels it)
#   -RestartAll       also restart DramaGen-ComfyUI and DramaGen-Ollama
#   -Rollback         restore the previous UI build (frontend\dist.prev) and restart the API
#
# Restarting services needs Administrator; the script asks for elevation (UAC) by itself.
# Logs: logs\deploy\deploy_<timestamp>.log

param(
    [string]$Message,
    [switch]$RequireClean,
    [switch]$CheckOnly,
    [switch]$SkipTests,
    [switch]$Force,
    [switch]$RestartAll,
    [switch]$Rollback
)

# PowerShell 5.1: no "Stop" around native exes (they log to stderr); check $LASTEXITCODE instead.
$ErrorActionPreference = "Continue"
$root     = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root "frontend"
$backend  = Join-Path $root "backend"
$python   = Join-Path $backend ".venv\Scripts\python.exe"
$dist     = Join-Path $frontend "dist"
$distNew  = Join-Path $frontend "dist.new"
$distPrev = Join-Path $frontend "dist.prev"
$api      = "http://127.0.0.1:8000"
$stamp    = Get-Date -Format "yyyyMMdd-HHmmss"

# ---------- elevation ----------

function Test-Admin {
    ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
}

if (-not $CheckOnly -and -not (Test-Admin)) {
    Write-Host "Restarting services needs Administrator - asking for elevation..." -ForegroundColor Yellow
    $argList = @("-NoExit", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "`"$PSCommandPath`"")
    foreach ($kv in $PSBoundParameters.GetEnumerator()) {
        if ($kv.Value -is [switch]) { if ($kv.Value) { $argList += "-$($kv.Key)" } }
        else { $argList += "-$($kv.Key)"; $argList += "`"$($kv.Value)`"" }
    }
    Start-Process powershell -Verb RunAs -ArgumentList $argList
    exit 0
}

# ---------- helpers ----------

$logDir = Join-Path $root "logs\deploy"
New-Item -ItemType Directory -Force $logDir | Out-Null
Start-Transcript -Path (Join-Path $logDir "deploy_$stamp.log") | Out-Null
$script:t0 = Get-Date

function Step($text) { Write-Host ""; Write-Host "==> $text" -ForegroundColor Cyan }
function Ok($text)   { Write-Host "    OK  $text" -ForegroundColor Green }
function Warn($text) { Write-Host "    !!  $text" -ForegroundColor Yellow }

function Fail($text) {
    Write-Host ""
    Write-Host "DEPLOY FAILED: $text" -ForegroundColor Red
    Write-Host "Log: $(Join-Path $logDir "deploy_$stamp.log")"
    Stop-Transcript | Out-Null
    exit 1
}

# git refuses repos owned by another account when elevated; this repo is ours.
$safeDir = $root -replace "\\", "/"
function Invoke-Git { & git.exe -c "safe.directory=$safeDir" -C $root @args }

function Get-Url($path, $timeout = 5) {
    try { return Invoke-WebRequest "$api$path" -UseBasicParsing -TimeoutSec $timeout } catch { return $null }
}

function Get-FileHashText($path) {
    if (Test-Path $path) { return (Get-FileHash $path -Algorithm SHA256).Hash } else { return "" }
}

function Restart-Api {
    Write-Host "    stopping DramaGen-API..."
    Stop-Service DramaGen-API -ErrorAction SilentlyContinue
    $deadline = (Get-Date).AddSeconds(30)
    while ((Get-Service DramaGen-API).Status -ne "Stopped" -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 500 }
}

function Start-Api {
    Write-Host "    starting DramaGen-API..."
    Start-Service DramaGen-API -ErrorAction SilentlyContinue
}

function Wait-Healthy($seconds = 90) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        $r = Get-Url "/api/health" 3
        if ($r -and $r.StatusCode -eq 200) { return ($r.Content | ConvertFrom-Json) }
        Start-Sleep -Seconds 2
    }
    return $null
}

function Rename-Dir($path, $newName) {
    # a just-stopped service can hold file handles for a few seconds: retry
    for ($i = 1; $i -le 10; $i++) {
        try { Rename-Item $path $newName -ErrorAction Stop; return }
        catch { if ($i -eq 10) { throw }; Start-Sleep -Seconds 1 }
    }
}

function Swap-Dist($newBuild, $backupName) {
    # current dist -> backup, new build -> dist; undo the first move if the second fails
    $backup = Join-Path $frontend $backupName
    if (Test-Path $backup) { Remove-Item $backup -Recurse -Force -ErrorAction Stop }
    $hadDist = Test-Path $dist
    if ($hadDist) { Rename-Dir $dist $backupName }
    try { Rename-Dir $newBuild "dist" }
    catch { if ($hadDist) { Rename-Dir $backup "dist" }; throw }
}

# ---------- rollback ----------

if ($Rollback) {
    Step "Rollback: restore previous UI build"
    if (-not (Test-Path (Join-Path $distPrev "index.html"))) { Fail "no previous build at $distPrev" }
    Restart-Api
    try { Swap-Dist $distPrev "dist.rolledback" } catch { Start-Api; Fail "could not restore the previous build: $_" }
    Start-Api
    if (-not (Wait-Healthy)) { Fail "API did not come back after rollback; check logs\api.err.log" }
    Ok "previous UI restored (the rolled-back build is in frontend\dist.rolledback)"
    Write-Host "Backend code is unchanged by rollback. To roll it back too:  git log --oneline; git checkout <deploy-tag> -- backend"
    Stop-Transcript | Out-Null
    exit 0
}

Write-Host "DramaGenAI deploy $stamp $(if ($CheckOnly) { '(check only)' })" -ForegroundColor White

# ---------- 1. preflight ----------

Step "Preflight"
foreach ($tool in "git", "node", "npm") {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "$tool not found on PATH" }
}
if (-not (Test-Path $python)) { Fail "backend venv missing: $python" }
Ok "tools: git, node $(node -v), npm, backend venv"

if (-not $CheckOnly) {
    $svcNames = @("DramaGen-API")
    if ($RestartAll) { $svcNames += "DramaGen-ComfyUI", "DramaGen-Ollama" }
    foreach ($s in $svcNames) {
        if (-not (Get-Service $s -ErrorAction SilentlyContinue)) { Fail "service $s not installed (scripts\install_services.ps1)" }
    }
    Ok "services installed: $($svcNames -join ', ')"

    $jobsResp = Get-Url "/api/jobs"
    if ($jobsResp) {
        $busy = @($jobsResp.Content | ConvertFrom-Json | Where-Object { $_.status -in "running", "queued" })
        if ($busy.Count -gt 0) {
            $what = ($busy | ForEach-Object { "$($_.kind) [$($_.project_id)] $($_.status)" }) -join "; "
            if ($Force) { Warn "jobs will be cancelled by the restart: $what" }
            else { Fail "jobs are running: $what. Wait for them, cancel them in the UI, or use -Force." }
        } else { Ok "no running jobs" }
    } else { Warn "API not reachable now; deploying anyway" }
}

# ---------- 2. source control ----------

Step "Source control"
$dirty = @(Invoke-Git status --porcelain)
if ($dirty.Count -gt 0) {
    if ($Message) {
        Invoke-Git add -A
        Invoke-Git commit -q -m $Message
        if ($LASTEXITCODE -ne 0) { Fail "git commit failed" }
        Ok "committed $($dirty.Count) change(s): $Message"
        $dirty = @()
    } elseif ($RequireClean) {
        $dirty | ForEach-Object { Write-Host "      $_" }
        Fail "working tree has uncommitted changes (-RequireClean). Commit them or pass -Message."
    } else {
        Warn "$($dirty.Count) uncommitted change(s) will be deployed but not tagged (use -Message to commit):"
        $dirty | Select-Object -First 15 | ForEach-Object { Write-Host "      $_" }
    }
}
$commit = (Invoke-Git rev-parse --short HEAD).Trim()
Ok "HEAD $commit on $((Invoke-Git rev-parse --abbrev-ref HEAD).Trim())"

# ---------- 3. dependencies ----------

Step "Dependencies"
$lockHash = Get-FileHashText (Join-Path $frontend "package-lock.json")
$lockMark = Join-Path $frontend "node_modules\.deploy-lock-hash"
if (-not (Test-Path (Join-Path $frontend "node_modules")) -or (Get-Content $lockMark -ErrorAction SilentlyContinue) -ne $lockHash) {
    Write-Host "    npm ci (package-lock changed)..."
    Push-Location $frontend; npm ci --no-audit --no-fund; $code = $LASTEXITCODE; Pop-Location
    if ($code -ne 0) { Fail "npm ci failed" }
    Set-Content $lockMark $lockHash -Encoding ascii
    Ok "frontend packages installed"
} else { Ok "frontend packages up to date" }

$reqHash = Get-FileHashText (Join-Path $backend "requirements.txt")
$reqMark = Join-Path $backend ".venv\.deploy-req-hash"
if ((Get-Content $reqMark -ErrorAction SilentlyContinue) -ne $reqHash) {
    Write-Host "    pip install -r requirements.txt (requirements changed)..."
    & $python -m pip install -q -r (Join-Path $backend "requirements.txt")
    if ($LASTEXITCODE -ne 0) { Fail "pip install failed" }
    Set-Content $reqMark $reqHash -Encoding ascii
    Ok "backend packages installed"
} else { Ok "backend packages up to date" }

# ---------- 4. tests ----------

Step "Tests"
if ($SkipTests) { Warn "skipped (-SkipTests)" }
else {
    Push-Location $backend; & $python -m pytest -q; $code = $LASTEXITCODE; Pop-Location
    if ($code -ne 0) { Fail "backend tests failed - nothing was deployed" }
    Ok "backend tests passed"
}
Push-Location $frontend; npx tsc -b; $code = $LASTEXITCODE; Pop-Location
if ($code -ne 0) { Fail "frontend type-check failed - nothing was deployed" }
Ok "frontend type-check passed"

# ---------- 5. build ----------

Step "Build UI"
$outDir = if ($CheckOnly) { Join-Path $env:TEMP "dramagen-build-$stamp" } else { $distNew }
if (Test-Path $outDir) { Remove-Item $outDir -Recurse -Force }
Push-Location $frontend; npx vite build --outDir $outDir --emptyOutDir --logLevel warn; $code = $LASTEXITCODE; Pop-Location
if ($code -ne 0 -or -not (Test-Path (Join-Path $outDir "index.html"))) { Fail "vite build failed - nothing was deployed" }
$sizeKb = [math]::Round(((Get-ChildItem $outDir -Recurse -File | Measure-Object Length -Sum).Sum) / 1KB)
Ok "built $sizeKb KB"

if ($CheckOnly) {
    Remove-Item $outDir -Recurse -Force
    Write-Host ""
    Write-Host "CHECK PASSED in $([math]::Round(((Get-Date) - $script:t0).TotalSeconds))s - run without -CheckOnly to deploy." -ForegroundColor Green
    Stop-Transcript | Out-Null
    exit 0
}

# ---------- 6. deploy ----------

Step "Deploy"
Restart-Api
try { Swap-Dist $distNew "dist.prev" } catch { Start-Api; Fail "could not swap the UI build (live UI unchanged): $_" }
Ok "UI build swapped in (previous one kept in frontend\dist.prev)"
if ($RestartAll) {
    foreach ($s in "DramaGen-Ollama", "DramaGen-ComfyUI") {
        Write-Host "    restarting $s..."
        Restart-Service $s -Force -ErrorAction SilentlyContinue
    }
}
Start-Api

# ---------- 7. verify ----------

Step "Verify"
$health = Wait-Healthy
$problems = @()
if (-not $health) { $problems += "API health check did not answer within 90 s" }
else {
    Ok "API up (ollama: $($health.ollama), comfyui: $($health.comfyui), scripts: $($health.script_provider))"
    if (-not $health.ollama) { Warn "Ollama is down - scripts will fail until it is up" }
    if (-not $health.comfyui) { Warn "ComfyUI is down - images/video will fail until it is up" }
    foreach ($path in "/api/projects", "/api/series", "/api/analytics/models", "/api/logs") {
        $r = Get-Url $path 15
        if ($r -and $r.StatusCode -eq 200) { Ok "GET $path" } else { $problems += "GET $path failed" }
    }
    $page = Get-Url "/" 10
    $expected = Get-Content (Join-Path $dist "index.html") -Raw
    if ($page -and $page.Content.Trim() -eq $expected.Trim()) { Ok "UI served is the new build" }
    else { $problems += "the served UI does not match the new build" }
}

if ($problems.Count -gt 0) {
    $problems | ForEach-Object { Write-Host "    FAIL $_" -ForegroundColor Red }
    Step "Rolling back the UI build"
    Restart-Api
    try { Swap-Dist $distPrev "dist.failed" } catch { Warn "could not restore the previous build: $_" }
    Start-Api
    if (Wait-Healthy) { Warn "previous UI restored; the failed build is in frontend\dist.failed" }
    Write-Host "Backend code on disk is the new version. See logs\api.err.log, fix, and deploy again."
    Fail "verification failed"
}

# ---------- 8. record ----------

Step "Record"
if ($dirty.Count -eq 0) {
    $tag = "deploy-$stamp"
    Invoke-Git tag -a $tag -m "Deployed $commit" | Out-Null
    if ($LASTEXITCODE -eq 0) { Ok "tagged $commit as $tag" } else { Warn "could not create tag $tag" }
} else { Warn "not tagged: deployed with uncommitted changes" }
Add-Content (Join-Path $logDir "history.log") "$stamp  $commit  $(if ($dirty.Count) { 'dirty' } else { 'clean' })  ok" -Encoding ascii

$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
       Where-Object { $_.IPAddress -like "192.168.*" } | Select-Object -First 1).IPAddress
Write-Host ""
Write-Host "DEPLOYED $commit in $([math]::Round(((Get-Date) - $script:t0).TotalSeconds))s" -ForegroundColor Green
Write-Host "Open: http://$(if ($ip) { $ip } else { '<this-pc>' }):8000"
Write-Host "Undo the UI:  deploy.cmd -Rollback"
Stop-Transcript | Out-Null
exit 0
