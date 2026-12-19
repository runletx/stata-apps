# Clean-environment smoke test of the built wheel. Summary only; details printed only for a failing step.
#
#   powershell -ExecutionPolicy Bypass -File scripts\smoke_wheel.ps1                 # newest dist\*.whl, Python 3.11
#   powershell -ExecutionPolicy Bypass -File scripts\smoke_wheel.ps1 -Python 3.12    # another interpreter
#   ... -Build        run `uv build` first;   -KeepTemp   keep the temp folder for inspection
#
# A new folder under %TEMP% gets a fresh uv venv with ONLY the wheel installed (dependencies from the package
# index). Every step runs with that folder as the working directory and `python -I`, so the repository's source
# can never be imported. Client configs are fake files in the temp folder; APPDATA / CODEX_HOME /
# CLAUDE_CONFIG_DIR / USERPROFILE are redirected there too, so the real configs cannot be touched.
# Needs a local Stata (doctor, MCP step). Exit code 1 if any step fails.
param([string]$Python = "3.11", [string]$Wheel = "", [switch]$Build, [switch]$KeepTemp)

$ErrorActionPreference = "Continue"
$repo = Split-Path -Parent $PSScriptRoot
if ($Build) {
  Push-Location $repo
  & uv build -q *> $null
  $code = $LASTEXITCODE
  Pop-Location
  if ($code -ne 0) { Write-Output "FAIL  build  (uv build exited $code)"; exit 1 }
}
if (-not $Wheel) {
  $w = Get-ChildItem (Join-Path $repo "dist") -Filter "stata_apps-*.whl" -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTime | Select-Object -Last 1
  if (-not $w) { Write-Output "FAIL  no wheel in dist\ (use -Build)"; exit 1 }
  $Wheel = $w.FullName
}
$tmp = Join-Path $env:TEMP ("stata-apps-smoke-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force $tmp | Out-Null
$home2 = Join-Path $tmp "home"
New-Item -ItemType Directory -Force $home2 | Out-Null
$venv = Join-Path $tmp "venv"
$py = Join-Path $venv "Scripts\python.exe"
$exe = Join-Path $venv "Scripts\stata-apps.exe"
$client = Join-Path $tmp "smoke_client.py"
Copy-Item (Join-Path $PSScriptRoot "smoke_client.py") $client
$csv = Join-Path $tmp "es_main.csv"
Copy-Item (Join-Path $repo "tests\data\es_main.csv") $csv

# fake client configs (one with tmonk's mcp-stata entry that must survive)
$desk = Join-Path $tmp "claude_desktop_config.json"
$cc = Join-Path $tmp "claude.json"
$codex = Join-Path $tmp "config.toml"
[IO.File]::WriteAllText($desk, "{`n  `"mcpServers`": {`n    `"mcp-stata`": {`n      `"command`": `"uvx`",`n      `"args`": [`"mcp-stata`"]`n    }`n  }`n}`n")
[IO.File]::WriteAllText($cc, "{`n  `"numStartups`": 1`n}`n")
[IO.File]::WriteAllText($codex, "[mcp_servers.stata]`ncommand = 'python.exe'`n")
$env:STATA_APPS_CLAUDE_DESKTOP_CONFIG = $desk
# never a real browser, never the user's clients.log
$env:STATA_APPS_AUTO_OPEN = "off"
$env:STATA_APPS_CLIENT_LOG = Join-Path $tmp "clients.log"
$env:STATA_APPS_CLAUDE_CODE_CONFIG = $cc
$env:STATA_APPS_CODEX_CONFIG = $codex
$env:CODEX_HOME = Join-Path $home2 ".codex"
$env:CLAUDE_CONFIG_DIR = $home2
$env:PYTHONIOENCODING = "utf-8"
$env:STATA_APPS_LOG_LEVEL = "WARNING"
Remove-Item Env:STATA_APPS_CLAUDE_CLI -ErrorAction SilentlyContinue
Remove-Item Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
# Stata is located before APPDATA/USERPROFILE are redirected (ado path lookups by Stata itself are not affected).

$failed = 0
$t0 = Get-Date
function Step([string]$name, [scriptblock]$body) {
  $log = Join-Path $tmp "$name.log"
  $start = Get-Date
  $summary = ""
  $ok = $false
  try { $r = & $body $log; $ok = [bool]$r.ok; $summary = $r.summary } catch { $summary = "$_" }
  $secs = [int]((Get-Date) - $start).TotalSeconds
  if ($ok) { Write-Output ("PASS  {0,-14} {1,4}s  {2}" -f $name, $secs, $summary) }
  else {
    $script:failed++
    Write-Output ("FAIL  {0,-14} {1,4}s  {2}" -f $name, $secs, $summary)
    if (Test-Path $log) { Get-Content $log -Tail 30 | ForEach-Object { Write-Output "      $_" } }
  }
}
function Run([string]$log, [string]$file, [string[]]$argv) {
  Push-Location $tmp
  & $file @argv *> $log
  $code = $LASTEXITCODE
  Pop-Location
  return $code
}

Step "install" {
  param($log)
  Push-Location $tmp
  & uv venv -q --no-config --python $Python $venv *> $log
  $c1 = $LASTEXITCODE
  & uv pip install -q --no-config --python $py $Wheel *>> $log
  $c2 = $LASTEXITCODE
  $where = & $py -I -c "import stata_apps, sys; print(stata_apps.__file__); print(sys.version.split()[0])" 2>> $log
  Pop-Location
  $inVenv = ($where | Select-Object -First 1) -like "$venv*"
  @{ ok = ($c1 -eq 0 -and $c2 -eq 0 -and $inVenv); summary = "Python $($where | Select-Object -Last 1), $(Split-Path $Wheel -Leaf), imported from the temp venv: $inVenv" }
}
Step "wheel-content" {
  param($log)
  $res = & $py -I $client wheel $Wheel 2> $log
  @{ ok = ($LASTEXITCODE -eq 0); summary = "$res" }
}
Step "version" {
  param($log)
  $code = Run $log $exe @("--version")
  $v = (Get-Content $log -Raw).Trim()
  @{ ok = ($code -eq 0 -and $v -eq "0.1.0"); summary = "stata-apps --version = $v" }
}
Step "doctor" {
  param($log)
  $code = Run $log $exe @("doctor")
  $text = Get-Content $log -Raw
  $m = [regex]::Match($text, "summary: ([^\r\n]*)")
  $okLines = ([regex]::Matches($text, "OK  ")).Count
  @{ ok = ($code -eq 0 -and $text -match "ado: reghdfe" -and $text -match "pystata"); summary = $m.Groups[1].Value }
}
Step "demo" {
  param($log)
  $in = Join-Path $tmp "empty-stdin.txt"
  [IO.File]::WriteAllText($in, "")
  $out = Join-Path $tmp "demo-out.log"
  $err = Join-Path $tmp "demo-err.log"
  $p = Start-Process -FilePath $exe -ArgumentList "demo" -WorkingDirectory $tmp -NoNewWindow -PassThru `
    -RedirectStandardInput $in -RedirectStandardOutput $out -RedirectStandardError $err
  try {
    $url = $null
    for ($i = 0; $i -lt 120 -and -not $url; $i++) {
      Start-Sleep -Milliseconds 250
      $t = Get-Content $out -Raw -ErrorAction SilentlyContinue
      if ($t -match "(http://127\.0\.0\.1:\d+/lab\?t=\S+)") { $url = $Matches[1] }
    }
    $res = if ($url) { & $py -I $client demo $url 2> $log } else { "no link printed" }
    $code = if ($url) { $LASTEXITCODE } else { 1 }
  } finally {
    & taskkill /PID $p.Id /T /F *> $null
    Start-Sleep -Milliseconds 300
  }
  @($out, $err) | ForEach-Object { Get-Content $_ -ErrorAction SilentlyContinue } | Add-Content $log
  $alive = [bool](Get-Process -Id $p.Id -ErrorAction SilentlyContinue)
  @{ ok = ($code -eq 0 -and -not $alive); summary = "$res; demo stopped: $(-not $alive)" }
}
Step "mcp-stdio" {
  param($log)
  Push-Location $tmp
  $res = & $py -I $client mcp $exe $csv 2> $log
  $code = $LASTEXITCODE
  Pop-Location
  @{ ok = ($code -eq 0); summary = "$res" }
}
Step "setup-preview" {
  param($log)
  $before = @($desk, $cc, $codex) | ForEach-Object { (Get-FileHash $_).Hash }
  $code = Run $log $exe @("setup")
  $text = Get-Content $log -Raw
  $after = @($desk, $cc, $codex) | ForEach-Object { (Get-FileHash $_).Hash }
  $same = (($before -join ",") -eq ($after -join ","))
  $baks = @(Get-ChildItem $tmp -Filter "*stata-apps-backup*").Count
  $adds = ([regex]::Matches($text, "will add stata-apps")).Count
  $keep = $text -match "left alone\): mcp-stata"
  @{ ok = ($code -eq 0 -and $same -and $baks -eq 0 -and $adds -eq 3 -and $keep -and $text -match [regex]::Escape($exe));
     summary = "3 clients previewed, files unchanged: $same, backups: $baks, mcp-stata listed as left alone: $keep" }
}

$total = [int]((Get-Date) - $t0).TotalSeconds
if ($KeepTemp) { Write-Output "temp folder kept: $tmp" }
else {
  Start-Sleep -Milliseconds 500
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  if (Test-Path $tmp) { Write-Output "note: could not delete $tmp completely" }
}
if ($failed) { Write-Output "SMOKE: $failed step(s) failed ($total s, Python $Python)"; exit 1 }
Write-Output "SMOKE: all 7 steps passed ($total s, Python $Python)"
exit 0
