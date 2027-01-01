$ErrorActionPreference = 'Stop'

$packageName = 'video-dl'
$toolsDir    = Split-Path -Parent $MyInvocation.MyCommand.Definition

# Injected at pack time by the release workflow from the artifact it just built
# and signed. Left as placeholders in the repo so a stray copy of this file can
# never point at a stale download.
$url64      = '$url64$'
$checksum64 = '$checksum64$'

# The portable zip, not the installer: the installer puts the app in the profile of
# whoever runs it, and Chocolatey runs elevated, so that would be the administrator's
# profile, invisible to whoever typed the command.
$appDir = Join-Path $toolsDir 'app'
$exe    = Join-Path $appDir 'current\video-dl.exe'

# An upgrade unpacks over the last version, whose files may no longer all exist.
if (Test-Path $appDir) { Remove-Item $appDir -Recurse -Force }

Install-ChocolateyZipPackage `
  -PackageName    $packageName `
  -UnzipLocation  $appDir `
  -Url64bit       $url64 `
  -Checksum64     $checksum64 `
  -ChecksumType64 'sha256'

# Turns the app's own updates off: it cannot write here, and Chocolatey updates it.
New-Item (Join-Path $appDir 'current\STORE_EDITION') -ItemType File -Force | Out-Null

# One command, not one per executable in the folder.
Get-ChildItem $appDir -Filter *.exe -Recurse | Where-Object FullName -ne $exe |
  ForEach-Object { New-Item "$($_.FullName).ignore" -ItemType File -Force | Out-Null }

# Marks the shim as a GUI app. Without it the shim waits for the window to
# close, so `video-dl` from a terminal blocks that terminal until you quit.
New-Item "$exe.gui" -ItemType File -Force | Out-Null

Install-ChocolateyShortcut `
  -ShortcutFilePath (Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'video-dl.lnk') `
  -TargetPath $exe `
  -Description 'A GUI for yt-dlp'

Write-Host 'Installed as the portable build, so it updates through Chocolatey rather than on its own.'
