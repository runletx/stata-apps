# README demo: record with REAL Stata (never the Mock engine), then convert to docs/img/demo.gif and demo.mp4.
#
#   powershell -ExecutionPolicy Bypass -File scripts\make_demo.ps1
#
# 1. frontend/e2e/demo.spec.ts drives the companion browser workbench through a stdio MCP client
#    (stata_run -> stata_event_study -> pin baseline -> tick a control -> export .do) and records a WebM;
#    the second test refreshes the README stills (docs/img/readme-*.png).
# 2. ffmpeg (must be on PATH) converts the WebM: MP4 (H.264, 1280 px) and GIF (960 px, 8 fps, 96 colours, ~4 MB).
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
Push-Location (Join-Path $repo "frontend")
try { npx playwright test -c e2e/playwright.config.ts e2e/demo.spec.ts; if ($LASTEXITCODE) { throw "recording failed" } }
finally { Pop-Location }
$webm = Get-ChildItem (Join-Path $repo "frontend\e2e\_out\demo\*.webm") | Select-Object -First 1
$img = Join-Path $repo "docs\img"
ffmpeg -y -v error -i $webm.FullName -vf "fps=30,scale=1280:-2" -c:v libx264 -pix_fmt yuv420p -crf 26 -preset slow -movflags +faststart -an (Join-Path $img "demo.mp4")
ffmpeg -y -v error -i $webm.FullName -vf "fps=8,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=96:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" (Join-Path $img "demo.gif")
Get-Item (Join-Path $img "demo.*") | ForEach-Object { "{0}  {1:N0} KB" -f $_.Name, ($_.Length / 1KB) }
