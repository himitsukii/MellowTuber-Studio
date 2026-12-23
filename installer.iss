; Inno Setup script for MellowTuber Studio (onedir PyInstaller build).
; Build the app first:  python -m PyInstaller --noconfirm --clean MellowTuberStudio.spec
; Then compile:         "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" installer.iss
;
; Default install folder: C:\Program Files\MellowTuber Studio (all users, admin).
; The setup dialog also offers "Install just for me" (no admin rights), which
; installs into %LOCALAPPDATA%\Programs\MellowTuber Studio by default.
; User data in %APPDATA%\MellowTuber Studio is never touched by setup/uninstall.

#define AppName "MellowTuber Studio"
#define AppVersion "0.6.0"
#define AppPublisher "MellowTuber"
#define AppExeName "MellowTuberStudio.exe"

[Setup]
AppId={{B7E4F1C2-6D3A-4F8E-9A15-2C7D8E9F0A1B}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
VersionInfoVersion=0.6.0.0
VersionInfoDescription={#AppName} Setup
VersionInfoProductName={#AppName}
VersionInfoProductVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
AllowNoIcons=yes
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=installer
OutputBaseFilename=MellowTuberStudio-Setup-{#AppVersion}
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
UninstallDisplayName={#AppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
; Do not let the uninstaller delete user settings/pictures in %APPDATA%.
; (They are not listed in [UninstallDelete] and never live in {app}.)

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce

[Files]
Source: "dist\MellowTuberStudio\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "README_RU.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\{#AppName}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExeName}"
Name: "{autoprograms}\{#AppName}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only generated files inside the install folder; %APPDATA%\MellowTuber Studio
; is intentionally left intact so the user keeps settings and pictures.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\resources"
