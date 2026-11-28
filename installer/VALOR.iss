; Inno Setup script -> produces VALOR_Setup.exe
; Business data lives in  Documents\VALOR  (created by the program) and is NEVER touched by
; install, upgrade or uninstall.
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
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "إنشاء اختصار على سطح المكتب"; GroupDescription: "اختصارات:"

[Files]
Source: "..\dist\VALOR\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "..\docs\دليل_المستخدم.html"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\VALOR"; Filename: "{app}\VALOR.exe"
Name: "{group}\دليل المستخدم"; Filename: "{app}\دليل_المستخدم.html"
Name: "{autodesktop}\VALOR"; Filename: "{app}\VALOR.exe"; Tasks: desktopicon

[Dirs]
Name: "{userdocs}\VALOR"

[Run]
Filename: "{app}\VALOR.exe"; Description: "تشغيل VALOR الآن"; Flags: nowait postinstall skipifsilent

; NOTE: there is intentionally NO [UninstallDelete] section for {userdocs}\VALOR.
