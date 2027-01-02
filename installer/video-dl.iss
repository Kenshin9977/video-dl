; The Microsoft Store's installer for video-dl, built with Inno Setup. Everyone else
; gets Velopack's (tools/pack_release.py), which is what makes the app update itself.
;
; Per-user install, no administrator rights.
;
; AppVersion and SourceDir are passed on the command line by the build workflow
; (iscc /DAppVersion=... /DSourceDir=...), so the version has one source, version.py.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "."
#endif

#define AppName "video-dl"
#define AppExe "video-dl.exe"
#define AppPublisher "Kenshin9977"
#define AppUrl "https://github.com/Kenshin9977/video-dl"

[Setup]
; A stable AppId is what lets an installer upgrade a previous install instead of
; stacking a second copy. Never change it.
AppId={{6F3A2C41-8B7D-4E29-9C15-video-dl-0001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#SourceDir}
OutputBaseFilename=video-dl-windows-store-setup
SetupIconFile={#SourceDir}\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; The app folder, with the STORE_EDITION marker that turns self-updating off. Its
; presence, not its contents, is the signal (updater/client.py).
Source: "{#SourceDir}\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[InstallDelete]
; Libraries of the previous version that this one may no longer have.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
; Directly under Programs, not in a one-app subfolder, so the Start Menu shows a
; single "video-dl" entry rather than a video-dl folder holding one shortcut.
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Whatever earlier versions left beside the app.
Type: filesandordirs; Name: "{app}"
