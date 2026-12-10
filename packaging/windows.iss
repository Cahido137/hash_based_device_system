[Setup]
AppId=HashDeviceSystem
AppName=HashDeviceSystem
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\HashDeviceSystem
DefaultGroupName=HashDeviceSystem
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64os
ArchitecturesInstallIn64BitMode=x64os
WizardStyle=modern

[Files]
Source: "..\dist\HashDeviceSystem\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\HashDeviceSystem"; Filename: "{app}\HashDeviceSystem.exe"

[Run]
Filename: "{app}\HashDeviceSystem.exe"; Description: "Launch HashDeviceSystem"; Flags: nowait postinstall skipifsilent
