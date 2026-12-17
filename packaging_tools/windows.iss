[Setup]
AppId=SpoolPilotV2Development
AppName=SpoolPilot V2 Development
AppVersion=0.1.0
DefaultDirName={localappdata}\Programs\SpoolPilot-V2-Dev
DefaultGroupName=SpoolPilot V2 Development
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=SpoolPilot-V2-Dev-Windows-x64
Compression=lzma2
SolidCompression=yes
UninstallDisplayIcon={app}\SpoolPilotDesktop.exe
DisableProgramGroupPage=yes
CloseApplications=no

[Files]
Source: "..\dist\SpoolPilot-V2\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "..\README.md"; DestDir: "{app}"
Source: "..\PARITY.md"; DestDir: "{app}"

[Icons]
Name: "{group}\SpoolPilot V2 Development"; Filename: "{app}\SpoolPilotDesktop.exe"

[Run]
Filename: "{app}\SpoolPilotDesktop.exe"; Description: "Open SpoolPilot V2"; Flags: nowait postinstall skipifsilent
