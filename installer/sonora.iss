; Inno Setup script for "Sonora Setup.exe" (run through installer/build_setup.py).
; Installs for the current Windows account only (no admin prompt), into %LOCALAPPDATA%\Programs\Sonora, with
; Start menu and Desktop shortcuts and an entry in Settings > Apps > Installed apps that uninstalls it.
; Your data (playlists, history, settings) lives in %LOCALAPPDATA%\Sonora, shared with the .bat version;
; uninstalling asks before deleting it.

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#ifndef DistDir
  #define DistDir "..\dist\Sonora"
#endif
#ifndef OutDir
  #define OutDir "..\dist"
#endif
; A test build installs under a different name, so it never touches a real installation
#ifdef TestBuild
  #define AppName "Sonora Test"
  #define AppGuid "{{6E2C1F0B-6B4F-4E4B-9E2C-7A5D3B8F1C21}"
#else
  #define AppName "Sonora"
  #define AppGuid "{{3F7A2B91-5C0D-4E8A-A1B6-9D2E4C6F8A10}"
#endif

[Setup]
AppId={#AppGuid}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=hypnix
AppPublisherURL=https://github.com/hypnix/Sonora
DefaultDirName={localappdata}\Programs\{#AppName}
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutDir}
OutputBaseFilename={#AppName} Setup
SetupIconFile=..\sonora.ico
UninstallDisplayIcon={app}\Sonora.exe
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
MinVersion=10.0

[Tasks]
Name: "desktopicon"; Description: "Put a {#AppName} shortcut on the Desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; an update replaces the whole program folder, so nothing from the old version lingers
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
; AppUserModelID: the same app ID Sonora gives itself (taskbar.py), so its taskbar button shows Sonora's icon
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\Sonora.exe"; Comment: "Sonora music player"; AppUserModelID: "hypnix.Sonora"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\Sonora.exe"; Comment: "Sonora music player"; AppUserModelID: "hypnix.Sonora"; Tasks: desktopicon

[Run]
Filename: "{app}\Sonora.exe"; Description: "Open {#AppName} now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent() then
  begin
    DataDir := ExpandConstant('{localappdata}\Sonora');
    if DirExists(DataDir) then
      if MsgBox('Also delete your Sonora data?' + #13#10 + #13#10 +
                'Your playlists, queue, listening history (Wrapped) and settings are in:' + #13#10 + DataDir + #13#10 + #13#10 +
                'Keep them if you might reinstall later: Sonora picks them up again.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DataDir, True, True, True);
  end;
end;
