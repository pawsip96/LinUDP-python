[Setup]
AppId=1.0.0
AppName=Torque Measurements App
AppVersion=1.0.0
AppPublisher=Your Company
DefaultDirName={autopf}\TorqueMeasurementsApp
DefaultGroupName=Torque Measurements App
OutputBaseFilename=TorqueMeasurementsApp_Setup
OutputDir=installer_output
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\TorqueMeasurementsApp.exe
SetupIconFile=ico\ypsn.ico

[Files]
Source: "dist\TorqueMeasurementsApp\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Torque Measurements App"; Filename: "{app}\TorqueMeasurementsApp.exe"
Name: "{autodesktop}\Torque Measurements App"; Filename: "{app}\TorqueMeasurementsApp.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"

[Run]
Filename: "{app}\TorqueMeasurementsApp.exe"; Description: "Launch Torque Measurements App"; Flags: nowait postinstall skipifsilent