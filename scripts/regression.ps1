# One-shot regression run: every test suite, summary only.
#
#   powershell -ExecutionPolicy Bypass -File scripts\regression.ps1            # everything (needs local Stata)
#   powershell -ExecutionPolicy Bypass -File scripts\regression.ps1 -NoStata   # only what runs without Stata
#
# Steps: Python tests (real_stata + mock), frontend unit tests, panel build, e2e with real Stata (basic-host),
# e2e companion browser (real Stata), e2e Table Kit (real Stata + Mock; Mock only with -NoStata), e2e Chart Kit +
# Graph Viewer (real Stata), e2e Mock demo. Full logs go to tests\_artifacts\regression\<step>.log;
# only a one-line summary per step is printed, plus the log tail of a failing step. Exit code 1 if any fails.
# Uses .venv\Scripts\python.exe directly (no `uv sync`, so a running stata-apps.exe does not block it).
#
#   ... -Smoke   also build the wheel and run scripts\smoke_wheel.ps1 (clean venv, needs Stata and the package
#                index for the dependencies; about 20 s). Optional because it builds into dist\.
param([switch]$NoStata, [switch]$Smoke)

$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
$py = Join-Path $repo ".venv\Scripts\python.exe"
$fe = Join-Path $repo "frontend"
$logs = Join-Path $repo "tests\_artifacts\regression"
New-Item -ItemType Directory -Force $logs | Out-Null
$env:PYTHONIOENCODING = "utf-8"
# no test run opens a real browser or writes the user's %APPDATA%\stata-apps\clients.log
$env:STATA_APPS_AUTO_OPEN = "off"
$env:STATA_APPS_CLIENT_LOG = Join-Path $logs "clients.log"

$steps = @(
  @{ name = "python";       dir = $repo; cmd = $py;  args = @("-m", "pytest", "-q", "-p", "no:cacheprovider") + $(if ($NoStata) { @("-m", "not real_stata") } else { @() });
     pat = '(\d+ (passed|failed|error)[^\r\n]*)' },
  @{ name = "frontend-unit"; dir = $fe; cmd = "npm.cmd"; args = @("test", "--silent"); pat = '(Tests\s+\d+[^\r\n]*)' },
  @{ name = "build";        dir = $fe; cmd = "npm.cmd"; args = @("run", "build"); pat = '(size [^\r\n]*)' }
)
if (-not $NoStata) {
  $steps += @{ name = "e2e-real-stata"; dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
  $steps += @{ name = "e2e-browser";    dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e:browser"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
  $steps += @{ name = "e2e-kit";        dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e:kit"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
  $steps += @{ name = "e2e-chart";      dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e:chart"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
} else {
  # Table Kit with the Mock engine only (recorded tables, no Stata)
  $steps += @{ name = "e2e-kit-mock";   dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e:kit", "--", "-g", "Mock"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
}
$steps += @{ name = "e2e-mock"; dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e:mock"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
# MCP Apps host without styles / switching theme / blocking data: fonts (Mock engine, no Stata)
$steps += @{ name = "e2e-client"; dir = $fe; cmd = "npm.cmd"; args = @("run", "e2e:client"); pat = '(\d+ (passed|failed)[^\r\n]*)' }
if ($Smoke -and -not $NoStata) {
  $steps += @{ name = "smoke-wheel"; dir = $repo; cmd = "powershell.exe";
               args = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $PSScriptRoot "smoke_wheel.ps1"), "-Build");
               pat = '(SMOKE: [^\r\n]*)' }
}

$failed = 0
$t0 = Get-Date
foreach ($s in $steps) {
  $log = Join-Path $logs "$($s.name).log"
  $start = Get-Date
  Push-Location $s.dir
  & $s.cmd @($s.args) *> $log
  $code = $LASTEXITCODE
  Pop-Location
  $secs = [int]((Get-Date) - $start).TotalSeconds
  $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
  if ($null -eq $text) { $text = "" }
  $clean = $text -replace "\x1b\[[0-9;]*m", ""
  $m = [regex]::Matches($clean, $s.pat)
  $summary = if ($m.Count) { $m[$m.Count - 1].Groups[1].Value.Trim() } else { "" }
  if ($code -eq 0) {
    Write-Output ("PASS  {0,-15} {1,5}s  {2}" -f $s.name, $secs, $summary)
  } else {
    $failed++
    Write-Output ("FAIL  {0,-15} {1,5}s  {2}  (exit {3}, log {4})" -f $s.name, $secs, $summary, $code, $log)
    ($clean -split "`n" | Select-Object -Last 30) | ForEach-Object { Write-Output "      $_" }
  }
}
$total = [int]((Get-Date) - $t0).TotalSeconds
if ($failed) { Write-Output "REGRESSION: $failed step(s) failed ($total s)"; exit 1 }
Write-Output "REGRESSION: all $($steps.Count) steps passed ($total s)"
exit 0
