; Copyright (c) 2026, Adel Noureddine.
; All rights reserved. This program and the accompanying materials
; are made available under the terms of the
; GNU Lesser General Public License v3.0 only (LGPL-3.0-only)
; which accompanies this distribution, and is available at:
; https://www.gnu.org/licenses/lgpl-3.0.en.html
;
; Author : Adel Noureddine

; Inno Setup script (6 or 7) of the Windows installer. tools/build_desktop.py
; compiles it after PyInstaller, with:
;
;   ISCC /DAppVersion=2.0.0 /DSourceDir=<the PyInstaller folder> /DOutputDir=<where to write> appcategorizer.iss
;
; It installs for the current user, without administrator rights, unless the
; person picks "all users" on the first page (or passes /ALLUSERS). Settings
; and the cache live in the user's own folders, so uninstalling keeps them.

#ifndef AppVersion
  #error Pass the version: /DAppVersion=x.y.z
#endif
#ifndef SourceDir
  #error Pass the PyInstaller folder: /DSourceDir=...\AppCategorizer
#endif
#ifndef OutputDir
  #define OutputDir "..\..\dist-desktop"
#endif

#define AppName "AppCategorizer"
#define AppExe "appcategorizer-gui.exe"

[Setup]
; Windows knows the installed app by this ID: never change it
AppId={{E972C727-99FC-4F43-A5BB-66E0E594B6DB}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Adel Noureddine
AppPublisherURL=https://www.noureddine.org/research/behave/
AppSupportURL=https://github.com/behaveproject/AppCategorizer/issues
AppUpdatesURL=https://github.com/behaveproject/AppCategorizer/releases
AppCopyright=Copyright (c) 2026, Adel Noureddine.
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}-{#AppVersion}-windows-x64-setup
SetupIconFile=..\icons\appcategorizer.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
; for the optional PATH entry
ChangesEnvironment=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath"; Description: "Add the appcategorizer command to PATH, to use it in a terminal"; GroupDescription: "Terminal:"; Flags: unchecked

[InstallDelete]
; the libraries of the version being replaced, which may differ from this one's
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// The PATH entry: the user's own PATH for a per-user install, the system's for all users.
function EnvironmentRoot: Integer;
begin
  if IsAdminInstallMode then
    Result := HKEY_LOCAL_MACHINE
  else
    Result := HKEY_CURRENT_USER;
end;

function EnvironmentKey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

procedure AddToPath(Dir: String);
var
  Paths: String;
begin
  if not RegQueryStringValue(EnvironmentRoot, EnvironmentKey, 'Path', Paths) then
    Paths := '';
  if Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Paths) + ';') > 0 then
    exit;
  if (Paths <> '') and (Copy(Paths, Length(Paths), 1) <> ';') then
    Paths := Paths + ';';
  RegWriteExpandStringValue(EnvironmentRoot, EnvironmentKey, 'Path', Paths + Dir);
end;

procedure RemoveFromPath(Dir: String);
var
  Paths: String;
  Start: Integer;
begin
  if not RegQueryStringValue(EnvironmentRoot, EnvironmentKey, 'Path', Paths) then
    exit;
  Paths := ';' + Paths + ';';
  Start := Pos(';' + Uppercase(Dir) + ';', Uppercase(Paths));
  if Start = 0 then
    exit;
  Delete(Paths, Start, Length(Dir) + 1);
  Paths := Copy(Paths, 2, Length(Paths) - 2);
  if Paths = '' then
    RegDeleteValue(EnvironmentRoot, EnvironmentKey, 'Path')
  else
    RegWriteExpandStringValue(EnvironmentRoot, EnvironmentKey, 'Path', Paths);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddToPath(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveFromPath(ExpandConstant('{app}'));
end;
