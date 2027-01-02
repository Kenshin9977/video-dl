# Runs before an upgrade and before an uninstall. A running program locks its files.
# Found by folder, so that another copy of video-dl is left running. /T takes its window
# along: that is a second program (flet.exe), run from the user's profile, which stays
# open when only video-dl.exe is stopped.
$appDir = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Definition) 'app'

$running = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith("$appDir\", 'OrdinalIgnoreCase') })
foreach ($process in $running) { & taskkill.exe /T /F /PID $process.Id | Out-Null }
if ($running) { $running | Wait-Process -Timeout 15 -ErrorAction SilentlyContinue }

# One that had just quit by itself is no reason to report a failure.
$global:LASTEXITCODE = 0
