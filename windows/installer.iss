; ESMAIRO per-user Windows installer. Build after windows/dist/ESMAIRO.exe exists.
[Setup]
AppId=ESMAIRO-Offline-Assistants
AppName=ESMAIRO
AppVersion=0.1.0
AppPublisher=ESMAIRO
DefaultDirName={userpf}\ESMAIRO
DefaultGroupName=ESMAIRO
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=installer
OutputBaseFilename=ESMAIRO-Setup-0.1.0
Compression=lzma
SolidCompression=yes
WizardStyle=modern
UninstallDisplayName=ESMAIRO
UninstallDisplayIcon={app}\ESMAIRO.exe
VersionInfoVersion=0.1.0.0
VersionInfoCompany=ESMAIRO
VersionInfoDescription=Offline owner-verified Persian assistant

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "dist\ESMAIRO.exe"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\ESMAIRO"; Filename: "{app}\ESMAIRO.exe"
Name: "{autodesktop}\ESMAIRO"; Filename: "{app}\ESMAIRO.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ESMAIRO.exe"; Description: "Launch ESMAIRO"; Flags: nowait postinstall skipifsilent
