# Runs before an upgrade and before an uninstall. A running program locks its files, and
# the window is a second one (flet.exe), which can outlive video-dl.exe. Found by folder,
# so that another copy of video-dl, or another app made with flet, is left running.
$appDir = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Definition) 'app'

$running = @(Get-Process | Where-Object { $_.Path -and $_.Path.StartsWith("$appDir\", 'OrdinalIgnoreCase') })
if ($running) {
  $running | Stop-Process -Force -ErrorAction SilentlyContinue
  $running | Wait-Process -Timeout 15 -ErrorAction SilentlyContinue
}
