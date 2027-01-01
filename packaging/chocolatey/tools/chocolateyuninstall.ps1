$ErrorActionPreference = 'Stop'

# Chocolatey removes only the files it finds as it left them. Everything in there is ours.
$appDir = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Definition) 'app'
if (Test-Path $appDir) { Remove-Item $appDir -Recurse -Force }

$shortcut = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'video-dl.lnk'
if (Test-Path $shortcut) { Remove-Item $shortcut -Force -ErrorAction SilentlyContinue }

Write-Host 'Your settings remain in %AppData%\video-dl.'
