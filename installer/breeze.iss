; Inno Setup script of the Breeze installer.
; Don't compile it directly: run `python installer/build_installer.py`, which
; prepares the private Python in build\installer\stage and passes AppVersion,
; StageDir and OutputDir to ISCC.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "..\build\installer\stage"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist\installer"
#endif

#define AppName "Breeze"
#define AppUrl "https://github.com/ryoxzdevz-byte/Breeze-Server-Manager"
; Same AppUserModelID as breeze.core.shortcuts: the taskbar groups the
; window with its shortcut and pinning it relaunches the app.
#define AppUserModelId "breeze.Breeze"

[Setup]
; Never change AppId: it's how a new installer recognises an older install.
AppId={{7F92D691-6470-4FC5-BEE3-FAA6B06D70D3}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Breeze
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
AppUpdatesURL={#AppUrl}/releases
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
VersionInfoDescription={#AppName} Setup
; Per-user install, no admin rights: the in-app updater runs pip on this
; Python, so its folder must stay writable by the user.
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#OutputDir}
OutputBaseFilename=breeze-setup-{#AppVersion}
SetupIconFile=..\src\breeze\static\logo.ico
UninstallDisplayIcon={app}\breeze.ico
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
; Close a running Breeze (its Python holds the Qt DLLs) before replacing files
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=auto

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"

[CustomMessages]
en.AppComment=Create and manage Minecraft servers
it.AppComment=Crea e gestisci server Minecraft

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Start every install/upgrade from a clean Python: no leftovers from older
; versions or from packages the updater installed. User data (servers,
; settings, logs) lives in %LOCALAPPDATA%\Breeze and is never touched.
Type: filesandordirs; Name: "{app}\python"
; The old product names left their icon and shortcuts behind.
Type: files; Name: "{app}\crafty.ico"
Type: files; Name: "{app}\mcsc.ico"
Type: files; Name: "{autoprograms}\Crafty.lnk"
Type: files; Name: "{autodesktop}\Crafty.lnk"
Type: files; Name: "{autoprograms}\Minecraft Server Creator.lnk"
Type: files; Name: "{autodesktop}\Minecraft Server Creator.lnk"

[Files]
Source: "{#StageDir}\python\*"; DestDir: "{app}\python"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\src\breeze\static\logo.ico"; DestDir: "{app}"; DestName: "breeze.ico"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m breeze"; WorkingDir: "{%USERPROFILE}"; IconFilename: "{app}\breeze.ico"; Comment: "{cm:AppComment}"; AppUserModelID: "{#AppUserModelId}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\python\pythonw.exe"; Parameters: "-m breeze"; WorkingDir: "{%USERPROFILE}"; IconFilename: "{app}\breeze.ico"; Comment: "{cm:AppComment}"; AppUserModelID: "{#AppUserModelId}"; Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m breeze"; WorkingDir: "{%USERPROFILE}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Registry]
; Login autostart entry: normally created, updated and removed by the app itself
; (breeze.core.autostart, Settings > Start Breeze when Windows starts). The
; installer creates it only when Breeze has never configured it, so the Discord
; bots can come online at login even if the window was never opened manually.
; A "disabled" marker in StartupApproved (written by the app or Task Manager)
; keeps a user's choice and is never overridden by an upgrade.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Breeze"; ValueData: """{app}\python\pythonw.exe"" -m breeze --background"; Flags: uninsdeletevalue; Check: ShouldWriteAutostart
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"; ValueType: none; ValueName: "Breeze"; Flags: uninsdeletevalue dontcreatekey
; Entries written by the older product names.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Crafty"; Flags: uninsdeletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"; ValueType: none; ValueName: "Crafty"; Flags: uninsdeletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "MinecraftServerCreator"; Flags: uninsdeletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"; ValueType: none; ValueName: "MinecraftServerCreator"; Flags: uninsdeletevalue dontcreatekey

[UninstallDelete]
; Files created after the install: bytecode caches, packages and launchers
; written by the in-app updater (pip).
Type: filesandordirs; Name: "{app}\python"
; The app can create the same desktop shortcut itself (Settings > Create
; desktop shortcut): without the app it would point to nothing.
Type: files; Name: "{autodesktop}\{#AppName}.lnk"
Type: dirifempty; Name: "{app}"

[Code]
// Write the login entry on install/upgrade unless the user disabled it:
// the app records its own choice, Task Manager writes 0x01/0x03/0x07.
function ShouldWriteAutostart(): Boolean;
var
  approved: AnsiString;
begin
  Result := True;
  if RegQueryBinaryValue(HKCU,
       'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run',
       'Breeze', approved) and (Length(approved) > 0) then
    if (approved[1] = #1) or (approved[1] = #3) or (approved[1] = #7) then
      Result := False;
end;
