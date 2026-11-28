; Inno Setup script -> produces VALOR_Setup.exe  (ASCII only on purpose)
#define AppName "VALOR"
#define AppVersion "1.0.0"

[Setup]
AppId={{8F2C6B1E-5A3D-4B7C-9E21-0A1B2C3D4E5F}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=VALOR
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=VALOR_Setup
SetupIconFile=..\assets\valor.ico
UninstallDisplayIcon={app}\VALOR.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\VALOR\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\docs\UserGuide_AR.html"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\VALOR"; Filename: "{app}\VALOR.exe"
Name: "{group}\VALOR User Guide (Arabic)"; Filename: "{app}\UserGuide_AR.html"
Name: "{autodesktop}\VALOR"; Filename: "{app}\VALOR.exe"; Tasks: desktopicon

[Dirs]
Name: "{userdocs}\VALOR"

[Run]
Filename: "{app}\VALOR.exe"; Description: "Launch VALOR now"; Flags: nowait postinstall skipifsilent
