; Faraday-<version>-Setup.exe: installs for the current user, no admin rights needed.
; Built by packaging\build.ps1, which passes AppVersion, SourceDir and OutputDir.
;
;   Program files : %LOCALAPPDATA%\Programs\Faraday (the folder 3.0.0's install.ps1 used, so it upgrades in place)
;   Shortcuts     : Start Menu, and the desktop if chosen
;
; Vaults (Documents\Faraday) and settings (%LOCALAPPDATA%\FaradayVault) are never
; touched by installing, upgrading or uninstalling.

#ifndef AppName
  #define AppName "Faraday"
#endif
#ifndef AppGuid
  #define AppGuid "90B08355-F297-465E-8EB8-1E8476DF4858"
#endif

[Setup]
AppId={{{#AppGuid}}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Crisp Tech
; Held by Faraday.exe and faraday-cli.exe. Setup asks to close them, because from 4.1.0 on it cannot do so itself.
AppMutex=PureTech.Faraday
VersionInfoVersion={#AppVersion}
VersionInfoCompany=Crisp Tech
VersionInfoDescription={#AppName} Setup
DefaultDirName={localappdata}\Programs\Faraday
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
; Only works for versions before 4.1.0 (see faraday/process_guard.py).
CloseApplications=yes
RestartApplications=no
SetupIconFile=faraday.ico
UninstallDisplayIcon={app}\Faraday.exe
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
OutputDir={#OutputDir}
OutputBaseFilename=Faraday-{#AppVersion}-Setup

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[InstallDelete]
; Libraries of the version being replaced, so none are left behind to mix with the new ones.
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{app}\uninstall.ps1"

[UninstallDelete]
; A folder made by 3.0.0's install.ps1 is not Setup's own, so it has to be named here. Only removed when empty.
Type: dirifempty; Name: "{app}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Faraday.exe"; AppUserModelID: "PureTech.Faraday"; Comment: "Offline vault by Crisp Tech"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Faraday.exe"; AppUserModelID: "PureTech.Faraday"; Tasks: desktopicon

[Run]
Filename: "{app}\Faraday.exe"; Description: "Start Faraday"; Flags: nowait postinstall skipifsilent
